---
id: SPEC-115
title: Granite Docling V2 reads scanned pages and photographed pages locally, in a second pinned runtime, with the OCR as cross-check and fallback
roadmap: R-03
status: ready
created: 2026-12-15
updated: 2026-12-15
---

## What we build

The owner's decision of 2026-12-15, relayed by the product session (translated): "Plan the switch now": a second
pinned runtime in which Granite Docling V2 500M (MLX) reads scans. The current Docling runtime stays as it is.

Today, on the Docling default route ([SPEC-090](SPEC-090-docling-is-the-default-route-for-qualified-formats.md)), a
PDF page that is a full-page scan gets its text from RapidOCR's Cyrillic recognizer (amendment 2,
[DEC-086](../decisions/DEC-086-local-ocr-reads-cyrillic-and-a-scanned-page-keeps-one-reading.md)). When the page model
(the `read_pages` job) reads the scan, its reading replaces the OCR text. A standalone picture keeps its OCR text and
the page model's readings side by side.

After this change, on an instance where the Granite runtime is configured and works:

- A full-page scan of a PDF that the page model did not read is read by Granite Docling V2, a 500M vision model that
  runs on the Mac's GPU through MLX. Its reading takes the place of the page's OCR text: headings, paragraphs, lists
  and tables with their cells, each with its position on the page.
- A standalone picture in which the OCR found text (a photographed page, a screenshot) is read the same way; its OCR
  text items give way to Granite's.
- The note says which text a local model read, and lists the words it is unsure of, with the OCR's word beside it
  where the two disagree. That list is in the note body, so search finds the OCR's word too.
- A Kazakh-bearing page or picture, mixed ones included, keeps its OCR text and is not sent to Granite (part 3 step 2,
  part 9): neither Granite model reads Kazakh small print as well as the OCR.
- When Granite is not configured, cannot use the GPU, fails, times out or returns nothing usable for a page, that page
  keeps the OCR text exactly as today. A Granite failure never fails, holds or reroutes a conversion.

Nothing leaves the Mac: the model is local, the worker runs with the network denied, and no key is involved. The
switch happens only after the measurement in part 8 passes its bars; until the build, every instance behaves as today.

### Facts this rests on (checked 2026-12-15)

- **The measurement** (`tests/measure/granite_scans/REPORT.md`, invented pages, persona Dauren Alzhanov, rechecked by a
  separate Verifier): Granite 500M equals the current OCR on Russian (91/91 words on the plain, poor and very poor
  pages within 2 words), beats it on a table (28/28 exact cells against 22/28) and on Latin words inside Russian (1
  look-alike against 6), and is weaker on Kazakh small print, where ғ қ ң ө ү і lose their marks (`сағат` → `сагат`).
  One plausible real-word substitution: `поставке` → `подрядке`, on the density router's coarse route. 1.0 to 2.8 s per
  page warm, about 1 s to load, peak memory footprint 3.4 to 3.7 GB.
- **The density router.** On all seven measured pages the router (`auto`) chose the coarse route. The fine route read
  the substituted word right, scored equal or better on six of seven pages (worse by one word on Kazakh), took
  0.95 to 2.66 s per page against 1.03 to 2.81 s, and used 77 MiB more MLX memory. The blank page was measured only
  on `auto` (coarse: 32 tokens, furniture only, empty Markdown); on the fine route it gives malformed DocLang (129
  tokens, then a deserializer error "mismatched tag"; reading 1, reproduced with `generate` and `stream_generate`).
- **Kazakh.** Over the Kazakh text of the existing pages (`kk` and the six Kazakh lines of `dense`), word recall is
  63/78 (80.8 %) for Granite on the fine route against 75/78 (96.2 %) for the current OCR; words with Kazakh letters
  kept: 40/54 against 51/54 (reading 1).
- **The 2B, measured** (`tests/measure/granite_scans/REPORT.md`, "Second round: the 2B model and the Kazakh question",
  recomputed by a separate Sonnet Verifier; runs `runs/all-*.json` and `runs/granite2b-coarse.json`, scores
  `runs/scores-2b.json`; two new invented pages from `scripts/make_pages_kk.py`): `ibm-granite/granite-docling-v2-2b-mlx`
  (8-bit, 3.0 GB on disk, coarse route only), with the OCR run in the pinned Docling runtime. Kazakh words kept, OCR /
  500M fine / 2B: `kk-small` 53/63, 29/63, 43/63; `dense` 24/26, 13/26, 13/26; `ru-kk-mix` 15/16, 7/16, 13/16; `kk`
  27/28, 27/28, 26/28. On the Russian pages the 2B equals the 500M except `ru-verypoor` (79/91 against 86/91). The 2B
  takes 2.25 to 5.54 s per page with text, 2.19 times the 500M fine route overall, peaks at 5.58 GB (decimal) and loads
  in 1.2 s. Neither model reaches the OCR on Kazakh small print or on mixed pages.
- **Telling a Kazakh page before Granite reads it** (REPORT.md, the same section, verified). Counting, in the page's OCR
  text, the Cyrillic words that hold a letter found only in Kazakh (`ә ғ қ ң ө ұ ү һ`, either case): 0 on every Russian
  page (`ru-plain`, `ru-table`, `ru-poor`, `ru-verypoor`) and on `mix`; `kk` 19 words (46.3 % of its Cyrillic words);
  `dense` 16 (10.1 %); `kk-small` 43 (50.0 %); `ru-kk-mix` 12 (21.4 %). The letter `і` is not usable: the OCR writes the
  Cyrillic `і` for a Latin `i` (`таіn`, `АPІ`), and it is also Ukrainian and Belarusian. The model's own probability
  cannot class a page: it exists only after the reading, and 4 of the 10 lost Kazakh marks above come with probability
  ≥ 0.88.
- **The import defect** (recon, section 1): docling-core moved `docling_core/experimental/doclang.py` to
  `docling_core/transforms/deserializer/doclang.py` in 2.80.0; docling 2.99 to 2.102 still import the old path in
  their VLM pipeline (`vlm_pipeline.py`, line 350, in 2.99). The current runtime's docling 2.99 with docling-core 2.82
  therefore cannot build a VLM pipeline for DocLang. Its OCR route never builds one, so the current runtime is not
  affected. In docling-core 2.110 the package `docling_core.experimental` exists, but not its module `doclang`.
- **Package constraints** (recon, section 2): mlx-vlm 0.8.x needs transformers ≥ 5.14; the current runtime has
  transformers 5.8.1, held below 5.9 by docling-ibm-models 3.15.0. A Granite reader cannot be added to the current
  runtime without changing its pins. The measurement ran on mlx 0.32.5, mlx-vlm 0.8.4, transformers 5.24.1 and
  docling-core 2.110.0.
- **Without docling and torch.** In a view of the measurement environment without torch, torchvision and docling (the
  shape the lock of part 1 will have), importing `mlx_vlm` and the DocLang deserializer took 1.1 s (2.7 to 3.1 s with
  torch and docling present in the Architect's sandboxed runs, 5.5 s in reading 2's unsandboxed one), and pixel values, DocLang and Markdown were byte-identical on `ru-table`, `dense` and `kk` (reading 1).
- **Metal in the sandbox** (recon, section 3; reading 1): under the worker's exact profile `(version 1) (allow default)
  (deny network*)`, `mx.metal.is_available()` is true, the default device is the GPU, and Granite's Markdown is
  byte-identical to an unsandboxed run at the same speed. Importing `mlx.core` and asking for Metal takes 0.05 s.
- **Token probabilities** (the Architect, rechecked by reading 1, in the measurement environment, on the same seven
  invented pages): mlx-vlm 0.8.4's `stream_generate` yields, for every generated token, the log-probabilities over the
  whole vocabulary (133,800 entries), never none, so the chosen token's probability is available. `generate` keeps
  only the last one, and on the speculative path (a draft model, or the MTP drafter that Docling 2.159's preset turns
  on) mlx-vlm returns none (its documentation of `generate_step`); `load()` drops the MTP heads unless a drafter is
  asked for. Taking each word's lowest token probability, on the fine route: 626 words, 22 not in the reference; below
  0.6, 0.7, 0.8 and 0.9 the flagged words are 7, 17, 22 and 36, of which 6, 9, 11 and 13 are wrong. The substitution
  `подрядке` (coarse route) has a token at 0.503, the second lowest of the 174 words of its page. Of the ten words
  where Granite (fine) lost a Kazakh mark, four have probability ≥ 0.88 (`сагат`, `кажет`, `жиналганнан` 1.00,
  `қурылгылар` 0.88), two 0.78 to 0.83, four under 0.70. The current OCR also wrote `сагат` and `оку`, so the
  cross-check catches neither; `оку` has probability 0.503 and is flagged under 0.70, so only `сагат` escapes both
  (reading 2). These are first-round figures at the first draft's threshold of 0.70; the threshold is now 0.80, set by
  part 8 on the realistic set (part 5).
- **The cross-check, simulated** (reading 1, Granite fine against the current OCR's output on the seven pages, word
  regex `[^\W_]+`, 20 wrong words by that count): with the folding of part 5 it catches 16 of 20 wrong words and lists
  3.4 % of the right words; without the look-alike folding and the space rule it lists 7.0 %, most of them from the
  OCR's look-alike Latin (`Кпоwlеdgе`, `АРІ`) and digit groups (`1200` against `1 200`). On `dense` it caught 12 of 14
  wrong words; `сагат` was missed.
- **Positions.** The DocLang deserializer gives every item a box on a 512 × 512 grid of the page (coordinates 0 to 511),
  origin at the top left; for example the table of `ru-table` at l=42, t=65, r=458, b=188 on the fine route.
- **The weights** used by the measurement: `ibm-granite/granite-docling-v2-500m-mlx`, revision
  `b0962ae8a2958cd3a77047935711409c9c8ebddd`, bf16; `model.safetensors` is 1,087,121,744 bytes with SHA-256
  `26ec996ed1a8790482751d935280d6c5e9cb19644032558a9abd213059d2e62f`. Hashing the eight files of part 1 takes about
  0.43 s warm. The downloaded folder also holds `README.md`, `model.sig`, `assets/`, `mtp/` and `.cache/`.

### 1 · The Granite runtime and its lock

The Granite runtime is a second Python 3.12 environment, apart from the pipeline's `uv.lock` and apart from the
Docling runtime. The pipeline never imports it; it runs its interpreter as a sandboxed worker, as it does Docling's.

- **Where the pins live.** `granite-runtime/requirements.in` in the module lists the top-level packages at exact
  versions: `mlx==0.32.5`, `mlx-vlm==0.8.4`, `transformers==5.24.1`, `docling-core==2.110.0` and `pillow==12.3.0`, the
  versions of the measurement environment. `granite-runtime/requirements.txt` is generated from it for Python 3.12 on
  macOS arm64 with every package pinned and hashed, and starts with a comment that says what the runtime is for and how
  it is installed. mlx 0.32.5 publishes no wheels for macOS 13 (the Orchestrator's compile of 2026-12-15 without the
  deployment target failed: no wheel with a matching platform tag such as `macosx_13_0_arm64`, the wheels listed
  being `macosx_14_0_arm64` and later; T-146 Evidence), so the lock compiles only with the deployment target set to
  14.0, which `uv pip compile` does not write into the lock's header, so the lock's own comment states it: `MACOSX_DEPLOYMENT_TARGET=14.0 uv pip compile --generate-hashes --python-version 3.12 --python-platform
  aarch64-apple-darwin granite-runtime/requirements.in -o granite-runtime/requirements.txt`. The compiled set is 81
  packages, with no torch. macOS 14 is therefore the floor of the Granite runtime. It holds no PDF library: pages reach
  it as PNGs. `docling-runtime/requirements.txt` is not touched.
- **No `docling` package.** The worker calls the model as its model card does (mlx-vlm) and turns DocLang into a
  document with docling-core's deserializer. It does not use Docling's VLM pipeline, because that pipeline's MLX preset
  runs the MTP drafter, under which no token probability is returned, and part 5 needs them. The set therefore holds
  docling-core (≥ 2.80, the version the measurement used) and no `docling` package, which also keeps torch out (a
  faster import and a smaller install, see Facts). The product session confirmed this runtime on 2026-12-15. Docling
  2.159 with its V2 preset was not chosen for two reasons: its MLX preset turns on the MTP drafter, under which mlx-vlm
  yields no token log-probabilities, and the guard of part 5 needs them; and it brings a larger install (docling and
  torch). The drafter is a preset setting; whether Docling's MLX engine passes token probabilities with it turned off
  was not checked, and is not needed by this design. DocLang still becomes a document and Markdown through Docling's own library, docling-core, so Docling stays
  the conversion route of the product's decision 350. ("Docling ≥ 2.103" was a phrase of the recon, not a request; the
  request was to fix the import at its root, part 2.)
- **How it is installed.** The install guide (`docs/install.md` of the repository) gains a section "The Granite
  runtime" after "The Docling runtime": a venv from Homebrew's Python 3.12, then `pip install --require-hashes
  --no-deps -r apps/mdfy-pipeline/granite-runtime/requirements.txt`; the weights downloaded once, while the Mac is
  online, by the Docling runtime's `hf` command at the pinned revision into a folder of the install's own files
  (`hf download ibm-granite/granite-docling-v2-500m-mlx --revision b0962ae8… --local-dir <folder>`); a `shasum -a 256`
  check of the eight files against the table below; and a one-line check that Metal is available in the sandbox. It
  needs Apple Silicon and macOS 14 or later. It takes about 1.1 GB for the weights plus about 1.0 GB for the installed
  environment (`du -sh` of the Orchestrator's installed Granite environment on 2026-12-15 gave 1.0G; T-146
  Evidence), which the guide states and AC-1 records again at the build's install.
- **How the worker chooses the runtime.** Two variables, both absolute paths, both set by the host or the LaunchAgent
  and never written into the module's files, receipts or logs:
  - `MEMORY_OS_GRANITE_PYTHON`, the Granite runtime's interpreter;
  - `MEMORY_OS_GRANITE_WEIGHTS`, the folder of the weights.

  With both set, a working Docling route and a passing start check (part 4), Granite reads. With either unset, nothing
  changes from today and the start line says `not_configured`. Unsetting them is the switch back.
- **Which model.** The 500M, as measured in part 9 (`GRANITE_MODEL = "500m"`). The table below pins it. The 2B's
  weights, downloaded for that measurement, stay outside the repository (the owner: "keep the weights") and are
  neither pinned nor read by the route.
- **The pinned weights, loaded from a private folder.** On every run the worker hashes the eight files below in the
  weights folder, refuses to read when any is missing or differs, then makes a folder of links to exactly those eight
  files and loads the model from it. That folder of links is made inside a work folder the host makes for each call
  (Amendment 3): mode 700, under the instance's `docling/` folder where the module keeps its workers' temporary
  files, named to the worker in the request, and removed by the host after the call, whatever its end. Nothing else in the weights folder (the MTP heads,
  the card, the download cache) can reach the loader. The constant `WEIGHTS` of the worker holds the table; the
  receipt records the digest of the manifest (SHA-256 of the compact JSON of the map below with sorted keys:
  `d9cac68d421add665bf609e16862fa252172e6849dfa62128e0157fd7c6e0da9`).

  | File | SHA-256 |
  |---|---|
  | `chat_template.jinja` | `a4b0bf4348b014acca131da664d05b61e39d5dc8af980f1913846a57ccc6d289` |
  | `config.json` | `7d28f137c5bdff9d2677b9f42115d2bd666afed9b8a33f934ba682722acadc59` |
  | `generation_config.json` | `a9841f04a9bdc454da2b014adabe9af0e2a8fa7b6a2672db28b61748628badc0` |
  | `model.safetensors` | `26ec996ed1a8790482751d935280d6c5e9cb19644032558a9abd213059d2e62f` |
  | `model.safetensors.index.json` | `1550d337a24e8ccad019227d2dfd3d7ca44a340ffe9805d7f4232e0798389638` |
  | `processor_config.json` | `cf36736a8c0cdc9cb2e357f293747d8d777e7b96b01c952e5eb569834ef259cd` |
  | `tokenizer.json` | `15021f1dcf6a15acdd41da0894165be39af26e75ca96b0bcd9db9a444fa62461` |
  | `tokenizer_config.json` | `a8a0bf02f3fdfde227f0365b65c9a6cd32f69fb69eec0903504267e1d943cca5` |

- **The owner's approval.** Writing `granite-runtime/requirements.txt` (a new lock) and installing it on any machine
  change the dependency set: they wait for the owner's approval, recorded in `OWNER.md` with its date and scope, as a
  precondition of the build step that writes and installs them (the module's `AGENTS.md`, "Project records"; Q-042).
  The measurement of part 8 needs neither: it runs in the measurement environment that already exists with the same
  four versions, and in the pinned Docling runtime for the OCR.

### 2 · The DocLang import, fixed at its root

The Granite worker imports `DocLangDocDeserializer` from `docling_core.transforms.deserializer.doclang`, where
docling-core 2.110.0 has it. No module of the Granite runtime's code path imports `docling_core.experimental.doclang`,
and the runtime holds no `docling` package whose older VLM pipeline could. Nothing maps the old module name to the new
one. The current runtime keeps docling 2.99 and docling-core 2.82: its broken import sits in a pipeline its worker
never builds, and fixing it there would change pins the owner asked to keep.

### 3 · Which pages Granite reads

**PDF, on the Office route of the default Docling route.** The Docling worker runs as today, then the page model reads
its slots as today (`read_office_slots`). Then:

1. **Admitted.** The full-page scan items (`full-page-scan:<page>`, made only for a page with no native text whose
   bitmap covers at least 70 % of it) whose picture slot did not end `read` (including a slot the page model abstained
   on, `model_abstained`, as on a blank page). A page the page model read keeps the page model's reading and is not
   sent to Granite (DEC-086's order: the page model's reading stands where there is one).
2. **Kazakh, decided before the reading.** The page's OCR text (already computed) is lower-cased, NFC-normalized and
   split into word tokens by the pattern `[^\W_]+`. A **Cyrillic word** is a token with at least one Cyrillic letter; a
   **Kazakh word** is a Cyrillic word that holds one of `ә ғ қ ң ө ұ ү һ` (`і` is not counted, see Facts). Tokens are
   counted each time they occur, not once per distinct word. The page is **Kazakh-bearing** when it has at least
   `KK_MIN_WORDS` (3) Kazakh words and they are at least `KK_MIN_SHARE` (2 %) of its Cyrillic words. The thresholds are checked again by part 8 (bar B10). A mixed page, Russian with Kazakh lines
   or paragraphs, is Kazakh-bearing as a whole: the page is the unit, because one reading of a page cannot be split
   between two readers without losing its order and its table structure, and the OCR reads such a page best (55/56 words
   on `ru-kk-mix`). While the constant `GRANITE_KAZAKH` is false (part 9), a Kazakh-bearing page keeps its OCR text and
   is not sent (`kept_ocr`). A page whose OCR found no text cannot be classed and is sent. The pages left after this
   rule are the file's **candidates**. (The existing `language_hint` is not used: it needs 200 letters and 90 % of one
   language, so it gives no answer on a mixed page.)
   Why this rule and these thresholds. It counts words, as the report's table does, because each Kazakh word is a word
   Granite may damage. Against the report's proposal (at least 3 words and at least 5 %), the share is lowered to 2 %:
   both separate every measured page (Russian 0 %, the lowest Kazakh-bearing page `dense` 10.1 %), but two Kazakh lines
   in a full Russian page (about 8 Kazakh words among about 300, some 2.7 %, an estimate that B10 measures with
   `ru-kk-lines`; reading 2 puts such pages at 1.7 to 3.5 %) would pass under 5 % and be damaged, while a wrong
   "Kazakh" only costs a Russian page Granite's gains, not its text: the OCR still reads it (word recall on the measured
   Russian pages 81.8 % on `ru-table` and 82.1 % on `mix`, where Granite does better, 92.3 % on `ru-verypoor`, 100 % on
   `ru-plain` and `ru-poor`). 2 % is near the low end; B10 on `ru-kk-lines` and part 8's choice of pair cover that. The three-word floor keeps a short
   Russian page that names one or two people or places spelled in Kazakh (`Әлжанов`) on Granite.
3. **Time.** The candidates of one file go to the worker in page order, at most `GRANITE_PAGE_LIMIT` (64) per call,
   the most the worker accepts (Amendment 2). A file with more candidates makes further calls, one after another.
   - **The file's time** is fixed once, when the file's first call is about to start (Amendment 2, reading A26):
     `file end = now + min(MEMORY_OS_DOCLING_TIMEOUT_SECONDS, deadline − now − GRANITE_DEADLINE_MARGIN)`, with the
     margin 20 s and the deadline the unit's (without a unit deadline, `now +` the setting alone). The file's budget,
     `file end − now` at that moment, is what `GRANITE_READ_STARTED` logs as `budget_ms`.
   - **Each call's budget** is `file end − now` when it is about to start. No call starts with under
     `GRANITE_PAGE_MIN` (15 s) to the file end: when the first call cannot start, no worker starts, the pages keep
     their OCR text and the file ends `granite_no_time`; when a later call cannot start, its pages and every later one
     end `not_started`.
   - **Within a call,** the worker starts no page with less than `GRANITE_PAGE_MIN` of the call's budget left, since one
     page may run to `GRANITE_MAX_TOKENS`, about 14 s at the measured 300 tokens per second, and returns what it read.
     The host kills it at the call's budget plus `GRANITE_KILL_GRACE` (10 s), so a kill comes at least 10 s before the
     deadline and the route still has time to render.
   - **What ends the file's calls.** A call that ran out of its budget (its last pages `not_started`), failed or timed
     out ends them: no later call is made, and a `not_started` page is never sent again. The pages of the failed or
     timed-out call and of every call not made keep their OCR text (part 4, the fallback); pages read by earlier calls
     keep Granite's reading.
4. **What the worker gets.** The scan's PNG that the Docling worker already rendered for the asset (page scale 2, that
   is 144 dpi, the scale the measurement used), with its SHA-256. Before sending, the host checks the PNG signature, the
   header's dimensions (the page size × 2, rounded up) and its size (the total stays under the asset limit the Docling
   worker already applies, 24 MiB). No PDF bytes go to the Granite worker. The page model's path re-rasterizes its
   crop from the source because that crop leaves the Mac; this one does not, and both workers are sandboxed without
   network, so the Docling worker's render is used as is.
5. **What replaces what.** For each page Granite read (outcome `read`, see the table below), every non-picture item of
   that page (all made by OCR) leaves the body and the receipt's `items`, exactly as DEC-086 drops them for a page model
   reading. After the scan picture item come, in Granite's order: a label item, Granite's items, and the
   uncertain-words item of part 5. Picture items of the page stay (the scan and any figure Docling's layout found in
   it), so `asset_count` does not change.
6. **Items, in the route's own forms.** Granite's DocLang is turned into a DoclingDocument by the deserializer, and its
   body items become receipt items in the forms the Docling worker writes (`render_items`), with kinds from
   `docling_comparison.ITEM_KINDS` only:
   - a title or section header → `heading` with its level (1 to 6);
   - consecutive list items of one list → one `list` item whose `text` holds the lines and whose `location.members`
     holds each member's id, marker, ordered flag and box;
   - a table → `table` with `rows` as the worker writes them; its caption → `paragraph` with `location.caption_for`
     naming the table;
   - code → `code`;
   - any other text item (paragraph, caption of a dropped picture, formula, key-value, checkbox, footnote) →
     `paragraph` with its text;
   - a picture element → dropped (the scan already stands there); furniture (page headers and footers outside the body
     layer) → dropped, as Docling's own pipeline does.

   Ids are `granite:<page>:<n>` (members `granite:<page>:<n>:<m>`). Each box is mapped from the 512 grid to the page's
   points (x × width / 512, y × height / 512) and stored as `location.bbox = {l, t, r, b, coord_origin: "TOPLEFT"}`,
   with `location.page`, `location.page_width`, `location.page_height` and `location.origin = "granite"`, so that
   `harness_structured.publication_map` projects it for search as it does Docling's boxes. The label and
   uncertain-words items are supplements (`supplement: true`, `location.origin = "generated"`, `location.granite_note =
   "label"` or `"uncertain"`).
7. **Validation before render.** The host validates each page's items before they join the file's items: every kind in
   the list above, text a non-empty string, rows a non-empty list of lists of strings, boxes inside the page, members
   well formed, at most 512 items and 32,000 characters of text per page, no reserved marker (no match of the route's `MARKER`, any version at a line's start, a `code` item's text included,
   and of its `TEXT_MARKER`, case-insensitive, and no `mdfy-v3-0-`, as the route checks its own body). A page that
   fails is `invalid` and keeps its OCR items. If the render of the joined items still raises (a defect the validation
   missed), the route renders again without any Granite item, ends the call `granite_reply_invalid`, and goes on: a
   Granite page never reaches `DOCLING_FALLBACK` or `UNIT_FAILED`.
8. **Chunks.** In each projected chunk proposal, every left-out OCR id of a Granite-read page is replaced by the page's
   Granite item ids in order, kept once per proposal. When no proposal named an OCR item of that page (the OCR found
   nothing), one proposal of the page's Granite ids is inserted in page order, before the first proposal that names an
   item of a later page. `docling_proposals` keeps the worker's raw chunks.
9. **The log line of DEC-086.** `DOCLING_SCAN_OCR_DROPPED`, once per PDF with at least one full-page scan, now reads:
   `pages` = scanned pages the page model read; `local` (new) = scanned pages Granite read; `items` = OCR items left out
   by either reading; `unread` = scanned pages with neither reading, whose OCR text stays.

**Standalone pictures, on the image route.** In `docling_image_trial.prepare`, the Granite step runs after
`read_units` (the page model's readings) and before the final render. A picture unit is admitted when its Docling reply
has `ocr_cells` ≥ 1 (the OCR found text); the Kazakh rule of step 2 applies to its OCR text. The candidates' normalized
frame PNGs (the ones the Docling worker read, bound by their pixel digests) go to the Granite worker in one call per
file: a conversion decodes at most 16 pictures (`MAX_DECODES` = 16 in `visual_input`), under the 64 a call takes, so
step 3's split never applies here. The time rule is step 3's, with the attempt deadline that `prepare` already
computes (`min(unit deadline, start + timeout)`) as the deadline: budget `min(MEMORY_OS_DOCLING_TIMEOUT_SECONDS,
attempt deadline − now − 20 s)`, no page started with under 15 s left, the kill at the budget plus 10 s, and no
worker under 15 s (`granite_no_time`). The
worst case, a worker that never returns, is killed at the attempt deadline less 10 s, so the route's own `confirm()`
after the Granite step still finds time left, and a Granite call cannot make the attempt end
`comparison_image_timeout`. A picture with no OCR text is not sent: a photograph without
writing gets no reading it cannot have.

**A known limit: larger pictures never reach Granite** (Amendment 3). The image route's existing raster guard
(`raster_bytes`, SPEC-090) runs on the normalized frame before Docling reads it, and this specification does not
change it. At scale 3 the frame's longer edge must stay within 5,200 pixels and its area within 16,000,000, so a frame
over 1,733 pixels on its longer edge or over about 1.78 megapixels is held. Such a picture ends `DOCLING_FALLBACK
stage=scope reason=docling_held docling_reason=comparison_image_raster_limit` and the earlier route reads it (the
picture model where one is configured). It is not lost, but Granite never sees it, and it writes no `GRANITE_*` line.
The measured `photo` (1654 × 2339, frame 1448 × 2048) is such a picture, and so is a typical phone photo. The same
photo scaled to 1100 × 1556 (1.71 megapixels; at scale 3, 3300 × 4668, inside both bounds) passes the guard, and on a
stand Granite read it (`outcome=read scaled=0`, about 1.9 s). Letting phone photos reach Granite would be a new path,
under the current freeze; it is a candidate for the owner after the volume run, not part of this specification.

For a picture Granite read, its OCR items (`origin: ocr`, paragraphs and tables) give way to Granite's items (ids
`picture-<n>/granite/<k>`, `origin: granite`, the forms of step 6, boxes mapped from the grid to the frame's pixels and
through the existing `pixel_box`), followed by the label and the uncertain-words items; region items stay. The page
model's scan and describe readings stay beside them, as they do beside the OCR text today (DEC-086 keeps both readings
on the image route). Validation and proposals follow steps 7 and 8.

**What Granite never reads.** Pages with native text, mixed pages and figures inside a page (the page model's mixed
mode and the OCR as today); pages and pictures the page model read (PDF); a page-limited item, a trial-listed digest
(`MEMORY_OS_T325_DIRECTORY`) and every file the earlier readers convert; DOCX, PPTX and XLSX pictures.

**The density router.** The worker runs the fine route on every page (`GRANITE_ROUTE = "fine"`); it does not call the
router. On every measured page the router chose the coarse route, and the coarse route made the one real-word
substitution. Part 8 measured `fine` against `auto` again on the realistic set (Amendment 1): the router chose coarse
on all 24 pages it read, `auto` kept 0.97 point less word recall (2053 against 2074 of 2168 words) and made 12
substitutions against 5. The rule asked for at least 0.5 point more with no more substitutions, so `fine` stays.

**The size of the input** (Amendment 1). The worker scales any image it is given, a PDF page's PNG or a picture's
frame, whose pixel count exceeds `GRANITE_MAX_PIXELS` = 2,100,000 (about 2.1 megapixels; the product session approved
"about 2 Mp"). The limit sits above every A4 and US Letter page at 144 dpi, so those are read exactly as part 8
measured them: PDFium rounds a page's sides up, and the set's pages (595.44 × 842.04 pt) render at scale 2 as
1191 × 1685 = 2,006,835 pixels; US Letter renders as 1224 × 1584 = 1,938,816. B1, B2, B4 and B7 therefore hold as
measured. Only larger inputs are scaled. With `s = sqrt(GRANITE_MAX_PIXELS / (width × height))`, the new size starts at
`w = round(width × s)` by `h = round(height × s)`, and then, while `w × h > GRANITE_MAX_PIXELS`, one pixel is taken
off the longer of the two (off `h` when they are equal); the image is resized once to the final `w × h` with Pillow's
Lanczos filter. In code: `while w * h > MAX: (h := h - 1) if h >= w else (w := w - 1)`. The examples:

| Input | Size | Start | Final |
|---|---|---|---|
| The measured photo in a PDF (`photo-pdf`) or given at its own pixels | 1654 × 2339 (3.87 Mp) | 1219 × 1723 | 1219 × 1722 |
| The photo's frame on the image route (`normalize_picture` bounds the longer edge to 2048; `visual_child.normalize` run on `photo.jpg` by the Architect) | 1448 × 2048 (2.97 Mp) | 1219 × 1723 | 1219 × 1722 |
| An A3 page at 144 dpi | 1684 × 2382 | 1218 × 1723 | 1218 × 1723 |
| A US Legal page at 144 dpi | 1224 × 2016 | 1129 × 1860 | 1129 × 1860 |
| The set's A4 pages; a true A4 page; US Letter | 1191 × 1685; 1191 × 1684; 1224 × 1584 | not scaled | not scaled |

A page larger than A4 or Letter is therefore read at less than 144 dpi (A3 at about 104 dpi, Legal at about 133 dpi):
the set holds no such page, so the effect on small print is not measured and is a known limit of this rule. The
scaling happens in the
worker, in memory, after the worker has checked the image's digest: the host still binds and checks the PNG it sends
(step 4, and the frame's pixel digest on the image route), and the scaled image never leaves the worker. Boxes need no
new mapping: DocLang's 512 grid is relative to the image the model saw, and the scaling keeps the whole frame, so the
whole frame maps onto the whole resized frame and a grid coordinate is the same fraction of both. The aspect ratio is
kept up to the loop's few pixels on the longer side (one for the photo; at most 15 in a sweep of sizes, on very long
thin images), which moves no box. The host maps it as before,
`x × width / 512` and `y × height / 512` with the original width and height, to the page's points (step 6) or to the
frame's own pixels and through `pixel_box` (pictures). The worker reports, per page, whether it scaled (`scaled`).

**The reading itself.** One `<doclang>` prompt through the processor's chat template, temperature 0, at most
`GRANITE_MAX_TOKENS = 4096` generated tokens per page (the densest measured page used 792 on the fine route), through
`stream_generate`, no draft model, no MTP drafter. Per page the worker returns one of these outcomes:

| Outcome | When | The page then |
|---|---|---|
| `read` | Generation ended under the token limit, by DocLang's stop string or by the end of generation without it (Amendment 2: the part 8 measurement's reader accepted such a reply when it deserialized, and its bars were measured under that rule; in fact every stored page of the measurement ended by the stop string, so no bar exercised this case), deserialized, and gave at least one body item with text | Granite's items, after the host's validation |
| `empty` | Deserialized, but no body item with text, or none left after part 5 point 4 (the worker reports `read`; the host turns it into `empty`) | keeps its OCR items |
| `truncated` | The token limit was reached (a loop or a page too dense) | keeps its OCR items |
| `invalid` | The deserializer failed (as on a blank page on the fine route), any other failure while reading this page (Amendment 2: the worker marks the page, names the error's class and goes on to the next), or the host's validation (step 7) failed | keeps its OCR items |
| `not_started` | Under 15 s of the call's budget were left before this page, or its call was not made (step 3) | keeps its OCR items |
| `failed`, `timeout` | Set by the host, not the worker: the page's call failed or timed out (part 4, the fallback) | keeps its OCR items |

A failure on one page never ends the call, with one exception: when the generation yields no log-probabilities
(`NoLogprobs`), the guard of part 5 cannot work, so the worker ends the call (`granite_worker_failed`,
`class=no_logprobs`). Every candidate page of that call, and of every call not made, keeps its OCR text; pages read by
earlier calls keep Granite's reading.

The outcome in `GRANITE_PAGE_READ` is the host's final one, after validation (step 7) and part 5 point 4. The host
writes that line for every candidate page (Amendment 2, reading A29): a page of a failed or timed-out call gets the
call's outcome (`failed` or `timeout`), a page of a call not made gets `not_started`, and a page the worker marked
`invalid` because its reading raised carries `class=worker_<Class>` (A33).

### 4 · Metal, the start check and the fallback

**At start**, after `DOCLING_RUNTIME_CHECKED`, the service checks the Granite runtime and logs
`GRANITE_RUNTIME_CHECKED outcome=available|unavailable reason=<first that applies>`:
`not_configured` (a variable unset), `docling_unavailable` (the Docling route is not available, so there is nothing for
Granite to replace), `interpreter_missing` (not an absolute path to an executable file), `weights_missing` (not an
absolute path, or the folder or one of the eight files is missing), `sandbox_missing`, `interpreter_broken` (the probe
below failed to run, exited otherwise or timed out), `metal_unavailable` (the probe ran and Metal is not available),
`check_failed` (the service's start check itself raised an error it did not expect: the route is reset and stays off
until restart, and the service starts; Amendment 3), or `-`.

The probe runs the Granite interpreter under `/usr/bin/sandbox-exec` with the worker's own profile, isolated (`-I -B`),
with the worker's environment, bounded by 10 s. It imports `mlx.core` and exits 3 when `mx.metal.is_available()` is
false or the default device is not the GPU. It then checks that the packages are present without importing them:
`importlib.util.find_spec("mlx_vlm")` and `find_spec("docling_core")` (top-level, which import nothing), and that the
file `transforms/deserializer/doclang.py` exists under `docling_core`'s `submodule_search_locations`. It reads no
weights and hashes nothing, so it stays well within the 30-second ready window (0.05 s measured for the Metal part).
It proves Metal in the same sandbox the worker uses.

**At every run** the worker checks again before it loads anything: Metal available and the GPU the default device,
then the eight weight files and their digests. It never falls back to the CPU. Its reasons, as `granite-child:<reason>`
on its last stderr line: `metal-unavailable`, `weights-unavailable`, `weights-mismatch`, `input-invalid`,
`load-failed`, `module-missing` (a `ModuleNotFoundError` in the runtime, Amendment 2), and `worker-<ErrorClass>` for
anything else that ends the call. The worker imports `mlx`, `mlx_vlm` and `docling_core` inside the handler that
writes these reasons, so a missing module is reported as `module-missing` and never as a bare traceback (reading
A34). A failure inside one page's reading does not end the call (part 3, outcome `invalid`), except `NoLogprobs`. Its environment is built like `read_worker`'s: `PATH` the
default path, `GRANITE_WEIGHTS`, `HF_HUB_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1`, `TRANSFORMERS_OFFLINE=1`,
`DO_NOT_TRACK=1`, `TOKENIZERS_PARALLELISM=false`, and nothing else; dependency output to stdout is discarded as the
Docling worker does, and stdout carries only the reply.

**The fallback.** Whatever ends the Granite call without a valid reply (one of those reasons, a missing module, a
signal, the timeout, an invalid reply), every candidate page of that call, and of every call not made, keeps its OCR
text; pages read by earlier calls of the same file keep Granite's reading (step 3). The conversion goes on and ends as
it would have without Granite for those pages. `GRANITE_READ_FINISHED` names the reason. A reason that means the runtime is
not there (`granite_metal_unavailable`, `granite_weights_unavailable`, `granite_weights_mismatch`,
`granite_runtime_unavailable`) turns Granite off until the service restarts, with one line
`GRANITE_RUNTIME_CHECKED outcome=unavailable reason=runtime_unavailable`; later files are not sent. A timeout or a
failed reply turns nothing off. Amendment 2 fixes which call failures mean the runtime is not there:
`granite_runtime_unavailable` is only an interpreter that is missing or cannot be run, and a worker that reports
`module-missing`. The host starts `/usr/bin/sandbox-exec`, not the interpreter, so it recognises the first case in two
ways (reading A27): before every call it checks that the Granite interpreter is an absolute path to an existing
executable file, the start check's `interpreter_missing` test; and a `sandbox-exec` exit whose stderr says its
`execvp()` failed (exit 71, "No such file or directory" or "Permission denied") is the same reason. Either turns
Granite off until restart. Any other OS error on the call (including `FileNotFoundError` or `PermissionError` raised
in the host itself) is `granite_worker_failed` and turns nothing off; so are the worker's `input-invalid`, `load-failed` and
`worker-<ErrorClass>`, whose code goes to the log as `class` (part 7). Under `MEMORY_OS_DSH_PROFILE` nothing differs: Granite never makes a unit fail.

### 5 · The guard against a plausible-word substitution

A vision model can write a real word that is not on the page (`поставке` → `подрядке`). Three marks guard the reader:

1. **The text is marked as a model's reading.** Before a page's or picture's Granite items, a label item says that the
   text below was read from the scan by a local model (it names Granite Docling and the page or picture), not by OCR.
   Every Granite item carries `origin: granite` in the receipt.
2. **Low confidence.** The worker returns, for each item, the words whose lowest token probability is under 0.90, with
   that probability (words are runs of `[^\W_]+`; a word's characters are mapped to tokens by decoding the token
   prefix, so a letter split over two tokens gets the lower probability). Each returned word names its place: the item
   (`granite:<page>:<n>`), within it the text unit (the item's text, a list member by its index, or a table cell by row
   and column), and the word's ordinal among that unit's `[^\W_]+` tokens (counting from 0, every occurrence counted), so
   that a word occurring twice, or in a table, is never ambiguous. A word under `GRANITE_THRESHOLD` (0.80, measured by
   part 8: right words flagged by probability alone are 2.34 % of the words at 0.8 and 1.74 % at 0.7, under the 3 %
   rule) is uncertain. A word the worker could not place on its tokens has no probability. It is an `unaligned` word
   (Amendment 2), and the worker returns each one with its place (item, text unit, occurrence, as above) and no
   probability. It is not uncertain by probability, so it is listed only when the cross-check of point 3 disagrees.
   On a page whose OCR holds no word it is dropped like a word under the threshold (point 4). `unaligned` is counted
   on every page, whether or not its words are dropped.
3. **The cross-check with the OCR.** The OCR text of the same page or picture comes free: the Docling worker already
   read it. Both texts are split into words and compared as sequences with a sequence matcher (no junk heuristic), each
   word reduced to a skeleton: NFC, case-folded, `ё` → `е`, and Cyrillic letters that look like Latin ones folded to
   the Latin letter (`а е о р с у х к м т в н і ј` → `a e o p c y x k m t b h i j`). A replaced span of at most 3 words
   on each side is a disagreement, unless its two sides are equal once their skeletons are joined without spaces (`1
   200` against `1200`, a word split in two). A longer span is a layout difference and is not listed. Granite's words
   in a disagreement are uncertain too, with the OCR's words of the span as the alternative. The fold list is exactly
   these 14 letters, the list part 8 measured B6 with (Amendment 2). Other look-alikes are not folded: the Cyrillic
   `п` against the Latin `n` is one, so on the `mix` page the OCR's `Кпоwlеdgе` against Granite's `Knowledge` is a
   disagreement and the word is listed as uncertain. That is noise in the list, not harm to the text.

After a page's or picture's Granite items, one supplement item lists its uncertain words in reading order: each
Granite word, with the OCR's words beside it where they disagree and a mark of low confidence where that applies. At
most 100 entries; more are counted ("and N more"). A page with no uncertain word gets no such item. The exact wording
is the implementer's; the meaning is fixed. Because the item is in the body and in the page's chunk, a search for the
OCR's word (`поставке`) finds the page. The receipt keeps the same list with probabilities under `office.granite` or
`image.granite` (no document text goes to the log).

4. **No witness: low-probability words are dropped** (Amendment 1). The OCR **holds no word** when, over every OCR item
   of the page or picture (paragraphs and table cells, counted before DEC-086's drop), the text tokenized as in part 3
   step 2 (NFC, lower-cased, `[^\W_]+`) gives no token; an OCR that failed or returned no item also holds no word. On
   the image route this can only be a picture whose `ocr_cells` ≥ 1 hold symbols alone, since a picture without OCR text
   is not sent. Then the cross-check has nothing to compare, and a noisy blank scan can make the model write words that
   are not there (measured on the blank scan `multi-p6`: `الدخل 2021/2022`, one Arabic word and two numbers, three
   tokens at probabilities 0.02, 0.04 and 0.43). On such a
   page the host drops every Granite word under `GRANITE_THRESHOLD`, and every `unaligned` word (no evidence either
   way; Amendment 2), instead of marking it, found by its place (point 2):
   - The word's characters leave its text unit; runs of whitespace left behind become one space, and the unit is
     trimmed. Punctuation and other non-word characters stay: on `multi-p6`, dropping the three words of
     `الدخل 2021/2022` leaves `/`.
   - A text unit with no word token left is empty: an item or list member whose text is empty is removed; a table cell
     becomes the empty string, and a row whose cells are all empty is removed; a table with no row left is removed, and
     so is a caption item whose `location.caption_for` names a removed table.
   - Ids and list members are not renumbered: kept items keep their ids, with gaps where items were removed.
   - If no item with text is left, the page's outcome is `empty` and it keeps its OCR items (if any).

   Words at or above the threshold stay and, with no OCR to compare, are not listed: a made-up word at 0.80 or above on
   such a page reaches the note unmarked. None occurred in the part 8 set; the risk is accepted (Amendment 1). The count
   of dropped words, `unaligned` ones included, goes to the log (`dropped`) and to the receipt as `dropped` in the page's or picture's entry of
   `office.granite.pages` or `image.granite.pictures`; their text goes nowhere.

Apart from point 4, neither the label nor the list changes the text Granite read: no word is replaced or removed.

**What the Harness reads.** The Harness describes PDF and picture bases from their receipts (`harness_structured`):

- The label and the uncertain-words items are not description source: `_duplicate_readings` adds the items with
  `location.granite_note` to the ids it masks, on every kind. The list holds the OCR's alternatives, some of them
  look-alike noise, which must not become claims.
- On the image route, the Granite items of a picture the page job scan-read are masked as its OCR items are today: an
  item with `origin: granite` of such a picture is masked by the same rule as an item with `docling_ref`. The page
  model's transcription stays the description source, as today.
- On a PDF, Granite never reads a page the page model read, so nothing more is masked; Granite's items on the other
  scanned pages are description source as the OCR items were.

### 6 · Settings

| Variable | Meaning |
|---|---|
| `MEMORY_OS_GRANITE_PYTHON` | Absolute path of the Granite runtime's interpreter |
| `MEMORY_OS_GRANITE_WEIGHTS` | Absolute path of the weights folder; passed to the worker in its environment (`GRANITE_WEIGHTS`) |

No other setting. These are constants of the code, set by parts 3, 8 and 9 and recorded in the task: `GRANITE_ROUTE`,
`GRANITE_THRESHOLD`, `GRANITE_MAX_TOKENS`, `KK_MIN_WORDS`, `KK_MIN_SHARE`, `GRANITE_MODEL`, `GRANITE_KAZAKH`,
`GRANITE_DEADLINE_MARGIN`, `GRANITE_PAGE_MIN`, `GRANITE_KILL_GRACE`, `GRANITE_MAX_PIXELS` and `GRANITE_PAGE_LIMIT`. `models.toml` gets no Granite section: like Docling, Granite is a local converter that
needs no key and sends nothing. `MEMORY_OS_DOCLING_TIMEOUT_SECONDS` bounds the call as in part 3.

`MEMORY_OS_FAULT` gains the step `granite` (mode `raise` only): `raise:<sha256>:granite` makes the Granite call of that
digest end as if the worker reported `metal-unavailable`, before any worker starts. It logs `FAULT_FIRED step=granite`
at importance 10 when it fires, as the other steps do, and `FAULT_ARMED` at start. `exit:<sha256>:granite` and any other
value refuse startup as today (`invalid_fault_config`).

### 7 · The log

Every per-unit line carries the unit's digest, epoch, unit and operation like the route's other lines. No line carries
a path, a word of the document or a weight digest beyond the receipt's. Every key and value fits the host's relay
(block names of at most 32 capitals and underscores, codes of at most 30 characters without a dash); new keys are added
to `tests/fixtures/host_vocabulary.json` and to the host's key forms. A Granite failure is a recovered problem (the
pages keep their OCR text), so its lines are at importance 8, not 10 ([logging rules](../architecture/LOGGING.md)).

| Block | Importance | When | Keys |
|---|---|---|---|
| `GRANITE_RUNTIME_CHECKED` | 9 | start; and once when a run finds the runtime gone | `outcome=available\|unavailable`, `reason` as in part 4 |
| `GRANITE_READ_STARTED` | 8 | a file with at least one admitted page or picture (step 1, before the Kazakh rule) | `kind=pdf\|image`, `pages` (candidates after the Kazakh rule), `kept_ocr` (Kazakh-bearing pages kept on OCR), `budget_ms` |
| `GRANITE_PAGE_READ` | 7 | every candidate page, once, whether or not its call was made or replied (part 3, under the outcome table) | `page` or `picture`, `outcome` as in part 3, `items`, `tokens`, `uncertain`, `disagreed`, `dropped` (all words dropped by part 5 point 4, `unaligned` ones included), `unaligned` (part 5 point 2, a separate count), `scaled` (0 or 1, part 3), `class` (for a page whose reading raised, else `-`), `duration_ms` |
| `GRANITE_READ_FINISHED` | 8 | each file with `pages` > 0, whether or not a worker started | `outcome=done\|failed\|timeout\|unavailable`, `count` (pages read), `granite_reason` (a code, `-` when done), `class` (with `granite_worker_failed`, below), `duration_ms`, `peak_mib`; over several calls, the sum of `count` and of the calls' `duration_ms`, and the highest `peak_mib` (reading A30) |
| `DOCLING_SCAN_OCR_DROPPED` | 8 | a PDF with a full-page scan, as today | `pages`, `items`, `unread`, and new `local`, as in step 9 |

`outcome=done` means the worker replied; pages it did not reach show as `not_started` in their `GRANITE_PAGE_READ`
lines and are not in `count`. `timeout` means the host killed the worker at its budget plus 10 s, or no worker started
(`granite_no_time`, `count=0`). New keys: `kept_ocr`, `budget_ms`, `tokens`, `disagreed`, `dropped`, `scaled`, `peak_mib`, `local` (counters)
and `granite_reason` (the form of `docling_reason`). Granite's codes: `granite_metal_unavailable`,
`granite_weights_unavailable`, `granite_weights_mismatch`, `granite_runtime_unavailable`, `granite_worker_timeout`,
`granite_worker_failed`, `granite_reply_invalid`, `granite_binding_invalid` (a reply page whose digest is not the one
sent), `granite_no_time`. With `granite_worker_failed` the key `class` carries the worker's own code, so the stage,
the reason and the error class are named once ([logging rules](../architecture/LOGGING.md), Amendment 2): `load_failed`, `input_invalid`,
`no_logprobs`, `os_error` (an OS error on the call other than a missing or unrunnable interpreter, part 4) or
`worker_<Class>` (the error class's name, cut to fit the relay's 30 characters); elsewhere `class=-`. New keys of
Amendment 2: `unaligned` (a counter) and `class`. A file read in several calls (part 3 step 3) still writes one
`GRANITE_READ_STARTED` and one `GRANITE_READ_FINISHED`. When a call fails or times out, `GRANITE_READ_FINISHED`
gives that call's outcome and reason; that call's pages carry its outcome, and the pages of calls not made end
`not_started`. When a call replied but ran out of its budget, or a later call is not started for lack of time, the
file ends `outcome=done`, and the pages not reached end `not_started`. `budget_ms` on `GRANITE_READ_STARTED` is the
file's time (part 3 step 3). A file with nothing admitted writes no `GRANITE_*` line. The existing lines between
`CONVERT_ROUTE_SELECTED` and `CONVERT_ROUTE_FINISHED` keep their meaning; `CONVERT_ROUTE_FINISHED` reads the same with
or without Granite.

From the log alone an agent can tell, for each file: which pages went to Granite, which stayed on the OCR and why,
which were read, how sure the model was in counts, how long it took and whether the runtime was turned off.

### 8 · Measurement before the switch

Before any build step, the measurement of `tests/measure/granite_scans/` is extended and run. No install, no download,
no model API: Granite runs in the existing measurement environment; the `ocr-current` reader runs in the pinned Docling
runtime (the interpreter `MEMORY_OS_DOCLING_PYTHON` names: docling 2.99.0, docling-core 2.82.0, docling-ibm-models
3.15.0, transformers 5.8.1), through the Docling worker's own `pdf_options`, and the report records both environments'
versions. All pages are invented, persona Dauren Alzhanov, made by its `make_pages.py`; after generation a search for
real names and addresses finds nothing. The report names no machine; it may give the chip class.

**New pages**, each with its reference text:

| Page | What |
|---|---|
| `photo` | A printed Russian page photographed: a perspective warp of at least 8°, light falling off by 40 % across the page, slight blur and JPEG compression; given both as a JPEG picture and as an image-only PDF |
| `stamp` | A Russian letter with a round stamp in blue ink and a signature over three lines of its text |
| `serif`, `mono`, `narrow` | The same Russian text set in a serif face, a typewriter face and a condensed sans at 9 pt, with bold and italic words |
| `multi` | A six-page PDF, in this order: a page with native text, the mixed page (native text and a picture holding printed text), three scanned pages (one with a table), a blank scanned page |
| `kk-small` | Eleven lines of Kazakh in small print (22 px), made by `scripts/make_pages_kk.py`; already measured |
| `ru-kk-mix` | Russian and Kazakh paragraphs in turn, made by `scripts/make_pages_kk.py`; already measured |
| `no-text` | A picture without writing (shapes and gradients) |
| `ru-kk-lines` | A full Russian page (at least 300 Russian words) with two short Kazakh lines in it, so that B10 tests the 2 % edge |
| `ru-kk-names` | A Russian page naming two people or places spelled in Kazakh (as `Әлжанов`, `Қарағанды`) |
| `kk-ru-mixed` | A Kazakh page with Russian terms and numbers |

The eight pages of the first measurement stay as the regression set.

**Readers.** `ocr-current`, `granite-fine` and `granite-auto` (the 500M), all through the same scoring as REPORT.md, plus the
guard of part 5 computed on the `granite-fine` output with that page's `ocr-current` text. Scores: CER; word recall
(multiset); exact table cells; look-alike words; substitutions (a wrong word of at least 4 letters whose edit distance to
its aligned reference word is 3 or more, as `подрядке`/`поставке`, distance 4); Kazakh-specific letters kept; the
guard's catch (wrong words that appear in the uncertain list) and its noise (right words listed); seconds per page warm;
load time; peak memory footprint. `blank` and `no-text` run on both routes.

**Bars.** For the reader chosen (the route rule of part 3):

| Bar | Passes when |
|---|---|
| B1 Russian | Word recall over all Russian text of the set ≥ 97 % and not more than 1 point under `ocr-current`; no Russian page under 90 % |
| B2 Tables | Exact cells ≥ 95 % and ≥ `ocr-current` |
| B3 Look-alikes | At most `ocr-current`'s count, and at most 2 in the set |
| B4 Substitutions | Counted over the pages the route sends to Granite (admitted and not Kazakh-bearing): at most 2, each of them in its page's uncertain list. The count over the whole set is reported beside it (Amendment 1; the earlier wording and its result are kept there) |
| B5 Kazakh | Over all Kazakh text (`kk`, `kk-small`, the Kazakh column of `dense`, the Kazakh paragraphs of `ru-kk-mix`): word recall ≥ 95 % and not more than 2 points under `ocr-current`; Kazakh-specific letters kept ≥ 95 % |
| B6 Guard | At least 50 % of the reader's wrong words are in the uncertain lists; right words listed are at most 5 % of its words |
| B7 Photographed page | Word recall ≥ 90 % and ≥ `ocr-current`, as JPEG and as PDF |
| B8 Controls | The blank page, `no-text` and the noisy blank scan `multi-p6` give outcome `empty` or `invalid` and add no word, on both routes, with part 5 point 4 applied (Amendment 1) |
| B9 Time and memory | Median ≤ 4 s and maximum ≤ 10 s per page warm, load ≤ 3 s, peak footprint ≤ 4.5 GB (decimal), the most tokens on any page ≤ half of `GRANITE_MAX_TOKENS`; every input scaled as part 3 "The size of the input" says (Amendment 1) |
| B10 Kazakh rule | Applied to `ocr-current`'s text of every page of the set: no Russian or English page is classed Kazakh-bearing (`ru-kk-names` and `mix` included), and every page with at least two Kazakh lines is (`kk`, `kk-small`, `dense`, `ru-kk-mix`, `ru-kk-lines`, `kk-ru-mixed`). On the pages measured so far it passes (Facts) |

**Constants set here**, each by its rule and recorded in the task's Evidence before the build: `GRANITE_ROUTE` (part 3);
`GRANITE_THRESHOLD`: the largest of 0.6, 0.7 and 0.8 at which right words flagged by probability alone stay at or under
3 % of the words; `KK_MIN_WORDS` and `KK_MIN_SHARE` stay at 3 and 2 % when B10 passes; if it does not, the pair that passes both halves
of B10 with no miss is taken, preferring a miss-free pair over one with no false "Kazakh" (the costs above), and if
none passes, nothing is built and the rule is revisited. `GRANITE_MODEL` and `GRANITE_KAZAKH` are part 9's.

**Measured on 2026-12-15** (REPORT.md, "Part 8 measurement (SPEC-115)" and "Verification of part 8", recomputed by a
separate Sonnet Verifier): `GRANITE_ROUTE = "fine"`, `GRANITE_THRESHOLD = 0.8`, `KK_MIN_WORDS = 3`,
`KK_MIN_SHARE = 2 %` (B10 passed: `ru-kk-lines` 9 words, 2.77 %; `ru-kk-names` 2 words, 1.96 %). B1, B2, B3, B6, B7
and B10 passed; B5 failed as part 9 expects; B4, B8 and B9 were changed by Amendment 1, and stand as follows for the
build gate:

- **B4** passes: 0 substitutions on the pages the route sends to Granite.
- **B8** is decided by AC-14's re-score of the stored fine and auto readings before the build. It passed in its first
  wording (`blank` and `no-text`), but `multi-p6` on the fine route gave `read` with three tokens before part 5 point 4.
- **B9** passes on the diagnostic run with the photo scaled: 4.06 GB peak footprint, with the time figures of the full
  runs, all inside their limits. That run scaled only the photo, to 1191 × 1684 (2.006 Mp, under the limit); every
  other input was read at its own size, as the limit of 2,100,000 now leaves them. So for the photo, B9's gate rests
  on a copy smaller than the 1219 × 1722 the rule now gives. AC-13 re-measures the photo at that size on the built
  worker after the build, both on the PDF route and as the image route's 1448 × 2048 frame.

**After the measurement.** If, for the 500M, B1 to B4 or B6 to B10 fail (B4, B8 and B9 as just stated), nothing is
built: the results go to the product session and this specification is revisited. B5 decides nothing by itself (part
9). A Verifier (Sonnet) recomputes every figure with its own scorer, as for the first measurement; this was done for
the measurement of 2026-12-15.

### 9 · The model: 500M, and Kazakh on the OCR (measured)

The owner decided on 2026-12-15 to measure the 2B checkpoint before the build, and the orchestrator measured it (Facts,
"The 2B, measured"). By the rule this specification set before the result:

| What the measurement found | `GRANITE_MODEL` | `GRANITE_KAZAKH` |
|---|---|---|
| The 500M passes B5 | `500m` | true |
| The 500M fails B5; the 2B passes every bar, with a median time per page at most twice the 500M's and a peak footprint at most 10 GB | `2b` | true |
| **The 500M fails B5; the 2B fails any bar, or is slower or larger than the line above allows** | **`500m`** | **false** |

The third line holds because the 2B fails B5 as well (Kazakh words kept on `kk-small` 43/63 and on `dense` 13/26,
against the OCR's 53/63 and 24/26). B5 alone decides: the 2B's speed (2.25 to 5.54 s per page, 2.19 times the 500M)
would meet the line's limits and is not a reason. So `GRANITE_MODEL = "500m"` and
`GRANITE_KAZAKH = false`: Kazakh-bearing pages, mixed ones included, keep their OCR text (part 3 step 2). The product
session accepted this on 2026-12-15.

- The build's measurement (part 8) re-measures B5 and B9 for the 500M on its realistic pages. If the 500M passes B5
  there, `GRANITE_KAZAKH` becomes true only with the product session's word, recorded in the task.
- Switching to the 2B, or to any other model, later needs a new measurement on the part 8 set and the product
  session's word; its weights table then replaces part 1's, and this specification is amended and read again.
- The 2B's weights stay outside the repository and are not deleted (the owner, 2026-12-15).

### 10 · The agent interface and the live check

The module's agent interface is unchanged: `memory-os serve` over HTTP (`POST /v1/notes`, `GET /v1/notes/{sha256}`,
`GET /v1/changes`, `POST /v1/notes/{sha256}/again`), the stored state in `door.sqlite3` and `docling/`, and the log on
stderr. On a stand with the app, its MCP (`processing`, `read_note`) shows the same note. The live check is a new
scenario, `scenarios/SPEC-115-granite-reads-scans.md`, with its driver `scenarios/check_granite_scans.py`, run by a
Verifier who did not build the change, on invented files only:

- **Corpus:** the `multi` PDF of part 8; the `photo` JPEG at its own 1654 × 2339 (the expected held case,
  Amendment 3); `photo-1100`, the same photo scaled to 1100 × 1556 as a JPEG, a picture within the raster limit of
  part 3 (its scale-3 raster, 3300 × 4668, is under `RASTER_AREA` 16,000,000 and the edge bound 5,200); the `no-text` picture; image-only PDFs of the `kk`,
  `ru-kk-mix`, `ru-kk-lines` and `ru-kk-names` pages; the `dense` page as an image-only PDF; a JPEG of the `ru-plain` page. Their digests are
  frozen in the driver before the run.
- **Instance A:** Docling route and Granite variables set, no page job, no Harness profile.
- **Instance B:** as A with a `read_pages` job on DeepSeek V4.1 Flash through OpenRouter, synthetic layer, an egress
  rule for the `multi` PDF's digest that lists no pages (a rule that lists pages would make the item page-limited and
  send it to the earlier reader). The page model reads the scans and the mixed page's picture: about five pictures,
  under USD 0.01, inside the module's limits.
- **Instance C:** as A with `MEMORY_OS_FAULT=raise:<multi digest>:granite`.
- **Instance D:** as A with `MEMORY_OS_GRANITE_WEIGHTS` naming a copy of the weights folder in which
  `generation_config.json` differs by one byte (the large file may be a link to the real one).
- **Instance E:** as A with `MEMORY_OS_DOCLING_TIMEOUT_SECONDS` set to the measured Docling time of the `photo-1100`
  JPEG (about 5.1 s measured on a stand) plus about 12 s: Docling itself still finishes, and the Granite budget is
  under 15 s. Too low, Docling times out and the picture goes to the earlier reader for a reason that is not
  Granite's. (The full-size `photo` would be held by the raster guard before Docling, so it cannot test this.)

### Out of scope

- The current Docling runtime, its pins, its OCR models and its worker's behaviour; Docling's own VLM pipeline.
- Mixed pages, figures inside pages, Office pictures, the earlier readers, trial-listed digests, text and media.
- Whether the page model's reading should give way to Granite's on a page both could read (open question 1).
- Sending fewer pages to the page model because Granite read them (a cost decision for the owner).
- The models page (SPEC-092) showing Granite as the scan reader (open question 3).
- Turning Granite on for any deployed instance or the customer's install: the variables are set there only on the
  owner's word. Notes already stored are not converted again; a new version or `again` uses Granite.
- A long-lived Granite worker; a CPU fallback; handwriting.
- Pictures the image route's raster guard holds (a frame over 1,733 pixels on its longer edge or about 1.78
  megapixels, which includes typical phone photos): they take the earlier route, as today (part 3, "A known limit").
  The guard is not changed here; letting them reach Granite is a candidate for the owner after the volume run
  (Amendment 3).

## Acceptance criteria

### AC-1 · The Granite lock is separate, hashed and installs from the pin alone; the Docling runtime is unchanged

- **Verified by:** after the owner's approval is recorded, a fresh venv from Python 3.12 and `pip install
  --require-hashes --no-deps -r apps/mdfy-pipeline/granite-runtime/requirements.txt`; `pip freeze` and `pip check` in
  it; `git diff` of `docling-runtime/requirements.txt` against the revision before the build; the install guide's
  weight check run against the downloaded folder.
- **Passes when:** the install succeeds with every hash checked; the freeze equals the pin file exactly; `pip check`
  reports nothing; mlx 0.32.5, mlx-vlm 0.8.4, transformers 5.24.1 and docling-core 2.110.0 are present and neither a
  `docling` nor a `torch` package is; `docling-runtime/requirements.txt` has no change; the eight weight digests equal
  the table of part 1; the installed environment's size (`du -sh`) is recorded in the task and the install guide
  states it.
- **Trace:** none (no running code of the service).

### AC-2 · The DocLang import is fixed at its root, with no shim

- **Verified by:** in the Granite runtime, `python -I -c "import docling_core.transforms.deserializer.doclang"`, and
  `python -I -c "import docling_core.experimental.doclang"`; a search of `src/memory_os/` and `granite-runtime/` for
  `docling_core.experimental` and for any assignment into `sys.modules`; the worker reading the `ru-table` page.
- **Passes when:** the first import succeeds; the second fails with `ModuleNotFoundError` (the old module is not
  recreated); the search finds no reference to the old module and no new `sys.modules` assignment (any existing one in
  `src/memory_os/` is listed with the revision before the build and is unchanged); the worker returns `read` for
  `ru-table` with a table of 28 cells.
- **Trace:** `GRANITE_PAGE_READ outcome=read items=<n> tokens=<n>`.

### AC-3 · The start check proves Metal in the worker's sandbox and names why Granite is off

- **Verified by:** `memory-os serve` started six times with `scenarios/service_env.py` and the Docling route on: with
  both Granite variables valid; without `MEMORY_OS_GRANITE_PYTHON`; with a relative interpreter path; with a weights
  folder missing `model.safetensors`; with the Docling variables unset; with an interpreter that exits 1 on any input.
  The start time to the ready line, each time.
- **Passes when:** the lines read `outcome=available reason=-`, `not_configured`, `interpreter_missing`,
  `weights_missing`, `docling_unavailable` and `interpreter_broken` in that order; the service is ready within 30 s in
  each, and the valid start is at most 1 s slower than the start without the Granite variables; no line holds a path.
  A unit test with a probe that exits 3 gives `metal_unavailable`; a unit test shows the probe imports neither
  `mlx_vlm` nor `docling_core` (they are absent from `sys.modules` at its end). A unit test whose start check raises
  an unexpected error gives `GRANITE_RUNTIME_CHECKED outcome=unavailable reason=check_failed`, leaves the route off
  and the service starting (Amendment 3). A unit test of a call shows the work folder made by the host with mode 700
  under the instance's `docling/` folder, named in the request, holding the worker's folder of links, and gone after
  the call, whether it read, failed or timed out.
- **Trace:** `DOCLING_RUNTIME_CHECKED`, then `GRANITE_RUNTIME_CHECKED` at importance 9.

### AC-4 · Granite reads exactly the scanned pages the page model did not read, and the rest is as today

- **Verified by:** instance A with the `multi` PDF over HTTP: `GET /v1/notes/{sha256}` until final, the receipt in
  `docling/`, `door.sqlite3` read-only, the log; a conversion of the same file on the same instance without the Granite
  variables as the reference; then instance B with the same file, and its receipt's `office.slots`; on a stand with the
  app, `read_note` over MCP. Unit tests with stubbed page jobs and a stubbed worker.
- **Passes when:**
  - On A: `GRANITE_READ_STARTED pages=4`; three `GRANITE_PAGE_READ` lines with `outcome=read` for the three scanned
    pages with text, and `outcome=empty` or `invalid` for the blank scan, which keeps today's items (AC-14).
  - On A, the native page and the mixed page: per page, the rendered blocks, and the items' ids, kinds, text and
    locations, equal the reference's (headings paths and byte offsets are not compared: they depend on the pages
    before).
  - On A, in the receipt: each read scan page has the scan item, a label item, its `granite:<page>:<n>` items with
    `origin: granite` and boxes inside the page in the form of part 3 step 6, and no item of that page made by OCR; the
    status is `ready` with chunks not null; the scanned table is an HTML table with every reference cell exact.
  - On B: the scans whose slot ended `read` have the page model's reading and no Granite item; the scans whose slot
    ended otherwise (the blank page's abstention among them) are sent; the expected `GRANITE_READ_STARTED pages=` is
    derived from `office.slots` and equals the line.
  - Unit tests: of two scans, the one the page model read is not sent and the other is read by Granite; a Granite page
    whose items include a list, a caption, code and a formula renders with kinds of `ITEM_KINDS` only; a page whose
    items fail validation is `invalid` and keeps its OCR items, and the file ends `done` on the Docling route; a render
    that still raises is redone without Granite items (`granite_reply_invalid`). Amendment 2:
    - 65 candidates go in two calls of 64 and 1, in page order. The file's time is fixed once, before the first
      call; the second call's budget is the file's end less the time spent, never the full setting again, and
      `GRANITE_READ_STARTED budget_ms` is the file's time. When under 15 s are left to the file's end, the second
      call is not started, its page ends `not_started`, and the file ends `outcome=done`. When the first call fails,
      no second call is made. When the first call ran out of its budget (its last page `not_started`), no second
      call is made and that page is not sent again.
    - Every candidate gets one `GRANITE_PAGE_READ` line: the pages of a failed call carry `outcome=failed`, those of
      a call not made `outcome=not_started`. Over two calls `GRANITE_READ_FINISHED` gives the summed `count` and
      `duration_ms` and the higher `peak_mib`.
    - A stubbed worker whose reading of one page raises marks that page `invalid` with `class=worker_<Class>` on its
      `GRANITE_PAGE_READ`, and reads the next.
    - A stubbed `NoLogprobs` in the second call ends it `granite_worker_failed class=no_logprobs`: the pages of
      that call keep their OCR text, and the pages read by the first call keep Granite's reading.
    - A reply that ended without the stop string, under the token limit, and deserialized is `read`.
  - The MCP note bytes equal the HTTP note bytes. The receipt's `markdown_sha256` equals the digest of the note body.
- **Trace:** `CONVERT_ROUTE_SELECTED route=docling`, `GRANITE_READ_STARTED`, `GRANITE_PAGE_READ` per candidate,
  `GRANITE_READ_FINISHED outcome=done`, `DOCLING_SCAN_OCR_DROPPED pages=0 items=<n> unread=1 local=3` on A (on B,
  `pages` = slots read among the scans, `local` = Granite pages read, `unread` = the rest), `CONVERT_ROUTE_FINISHED
  route=docling fallback=none outcome=done`.

### AC-5 · A photographed page given as a picture is read by Granite; a picture without writing is not sent; the picture's time holds

- **Verified by:** instance A with the `photo-1100` JPEG (1100 × 1556, within the raster limit of part 3;
  Amendment 3), the full-size `photo` JPEG, the `ru-plain` JPEG and the `no-text` picture over HTTP; their receipts;
  the log; instance E with the `photo-1100` JPEG; a unit test of the image route with a stubbed worker that never
  returns, so the host kills it.
- **Passes when:** the `photo-1100` note holds the label, Granite's items in place of its OCR paragraphs, and at
  least 90 % of the reference's words; its region items are kept; its receipt is `ready` or, as today for a picture
  without a chunk proposal, `failed / comparison_chunks_missing` with the base published. The full-size `photo` is
  held by the raster guard, as part 3's known limit says: `DOCLING_FALLBACK stage=scope reason=docling_held
  docling_reason=comparison_image_raster_limit`, the earlier route's note, and no `GRANITE_*` line. The `no-text`
  picture has no Granite line, no label and the same note as without the Granite variables. On E, `photo-1100`
  keeps its OCR text and ends `CONVERT_ROUTE_FINISHED route=docling fallback=none outcome=done`. In the unit test, the kill comes at the
  budget plus 10 s and at least 10 s before the attempt deadline, the file ends `done` on the Docling route, and no `comparison_image_timeout` is
  raised; a second case with an attempt deadline 34 s away starts no worker (budget 14 s).
- **Trace:** for `photo-1100`, `GRANITE_READ_STARTED kind=image pages=1`, `GRANITE_PAGE_READ picture=1 outcome=read
  scaled=0` (1.71 megapixels, under `GRANITE_MAX_PIXELS`); for the full-size `photo`, the `DOCLING_FALLBACK` line
  above and no `GRANITE_*` line; for `no-text`, no `GRANITE_*` line; on E, `GRANITE_READ_FINISHED outcome=timeout
  granite_reason=granite_no_time count=0`.

### AC-6 · The note marks the model's reading and lists the uncertain words with the OCR's alternative

- **Verified by:** instance A with the `dense` PDF over HTTP; the note body; the receipt's `office.granite`; a search
  of the note body for the OCR's form of each disagreement; unit tests of the cross-check and of the list.
- **Passes when:**
  - The page's Granite text is preceded by a label that says a local model read it; one uncertain-words item follows
    it.
  - It lists at least half of the words that the measurement of part 8 found wrong on this page with the chosen route,
    and the task records which.
  - Where Granite and the OCR disagree, the OCR's words appear beside Granite's, so a body search for the OCR's form
    finds the note.
  - On a page where the OCR found a word, Granite's own text is unchanged by the guard (its words in the items equal
    the worker's reply); part 5 point 4 is AC-14's.
  - Unit tests: `Knowledge` against `Кnоwlеdgе` (Cyrillic `К о е е`, Latin `n`; Amendment 2) and `API` against `АРІ`
    are not disagreements (look-alike folding); `Knowledge` against `Кпоwlеdgе` (Cyrillic `п`, not in the fold list) is
    one, and the word is listed; a word without a probability (`unaligned`) is listed only when the cross-check
    disagrees; `1 200` against `1200` and a word split in two are not disagreements (spaces inside a span); `ё`/`е` and case are
    not; a replaced span of more than 3 words is not listed; `поставке` against `подрядке` is; a list over 100 entries
    ends with the count of the rest; a page with no uncertain word has no list item.
- **Trace:** `GRANITE_PAGE_READ uncertain=<n> disagreed=<n>` with n > 0.

### AC-7 · Without Metal, with wrong weights, or after a failed call, the pages keep their OCR text and the conversion is not harmed

- **Verified by:** instances C and D with the `multi` PDF, then a second scanned file on each; unit-level stubs of a
  Granite interpreter that sleeps past the budget and of one whose reply is not JSON; unit-level stubs of the call's
  failures of Amendment 2 (a missing interpreter, an unrunnable one, another OS error, a worker reporting
  `module-missing`, `load-failed` or `worker-ValueError`), each started through `/usr/bin/sandbox-exec` as the real
  call is; a stub whose interpreter is removed after the start check, so the check before the call finds it missing;
  a stub of a worker whose runtime lacks `mlx_vlm`, which must end with `granite-child:module-missing` and no bare
  traceback; the notes, receipts and logs; the conversion of the same file
  without the Granite variables as the reference.
- **Passes when:** on C and D the note body is byte-equal to the reference, the receipt names no Granite item, the
  unit ends `fallback=none outcome=done`; the second file sends nothing to Granite. The timeout and the invalid reply
  leave the pages on OCR with the reasons below, and the next file is still sent. Under `MEMORY_OS_DSH_PROFILE` (unit
  level) the same cases end `done`, never `UNIT_FAILED`.
  - **Missing or unrunnable interpreter (found by the check before the call, or by `sandbox-exec`'s `execvp()`
    failure), or `module-missing`:** `granite_runtime_unavailable`, and Granite is off until restart.
  - **Another OS error:** `granite_worker_failed class=os_error`.
  - **`load-failed`:** `granite_worker_failed class=load_failed`.
  - **`worker-ValueError`:** `granite_worker_failed class=worker_ValueError`.

  In each `granite_worker_failed` case nothing is turned off, and the next file is still sent.
- **Trace:** C: `FAULT_ARMED` at start, `FAULT_FIRED step=granite`, `GRANITE_READ_FINISHED outcome=unavailable
  granite_reason=granite_metal_unavailable`, `GRANITE_RUNTIME_CHECKED outcome=unavailable reason=runtime_unavailable`
  once; D: the same without the fault lines and with `granite_weights_mismatch`; timeout: `outcome=timeout
  granite_reason=granite_worker_timeout`; invalid reply: `outcome=failed granite_reason=granite_reply_invalid`;
  `DOCLING_SCAN_OCR_DROPPED … local=0`.

### AC-8 · A Kazakh-bearing page is classed before the reading and stays on the OCR

- **Verified by:** instance A with the `kk`, `ru-kk-mix`, `ru-kk-lines` and `ru-kk-names` PDFs; the log and the notes;
  the conversions of the same files without the Granite variables as the reference; unit tests of the rule and of the
  branch `GRANITE_KAZAKH = true`, which is present in the code and off by its constant.
- **Passes when:** `kk`, `ru-kk-mix` and `ru-kk-lines` are classed Kazakh-bearing, keep their OCR text, are not sent,
  and their notes equal the reference; `ru-kk-names` is not classed and is read by Granite. Unit tests: the thresholds
  at their edges (2 and 3 Kazakh words; 1.9 % and 2.0 %); a repeated word counted each time; a token with Latin and
  Cyrillic letters counted as Cyrillic; `і` alone never classes a page; a Latin word never counts; a
  page whose OCR found no text is sent; with `GRANITE_KAZAKH` true a Kazakh-bearing page is sent.
- **Trace:** for a kept page, `GRANITE_READ_STARTED pages=0 kept_ocr=1`, no `GRANITE_PAGE_READ` or
  `GRANITE_READ_FINISHED` line, and `DOCLING_SCAN_OCR_DROPPED unread=1 local=0`; for a read page,
  `GRANITE_PAGE_READ outcome=read`.

### AC-9 · The measurement passed its bars before the build, and the live conversion stays within them

- **Verified by:** the task's Evidence: the part 8 table for every reader and page, the bars, the constants with the
  rule that set each, and the Verifier's recomputation; the AC-4 run on A, done twice in a row, timed from
  `step_finished` and sampled for the peak memory footprint of the service's process tree every 100 ms.
- **Passes when:** every bar of part 8 but B5 passes for the 500M, B4, B8 and B9 as Amendment 1 words them (B9's
  footprint confirmed after the build by AC-13), and the constants are recorded with the figures that set them; in the second (warm) run the `multi` PDF's conversion takes at most the
  conversion without Granite plus 4 s per page sent plus 6 s for the call (about 1.1 s import, 0.4 s hashing, 1 s
  load, and the blank page); the first (cold) run is reported, not judged; the tree's peak footprint is at most the peak
  without Granite plus 4.5 GB; no Granite call reaches its budget.
- **Trace:** `GRANITE_READ_FINISHED duration_ms peak_mib`, `CONVERT_ROUTE_FINISHED duration_ms`.

### AC-10 · Nothing leaves the Mac and no path, word or key reaches a log

- **Verified by:** the AC-4 and AC-5 runs on instance A with a loopback proxy as the only route out, and its request
  log; the worker's command line and environment (`ps` during a run); a search of the relayed log, the receipts'
  `granite` sections and the evidence folder for the weights folder's path, the interpreter's path, the forbidden
  strings of the repository and the words of the corpus.
- **Passes when:** the proxy records no request on A; the worker runs under `sandbox-exec` with the profile
  `(version 1) (allow default) (deny network*)` and the environment of part 4 only; the search finds no path and no
  corpus word in the log or the evidence folder; the uncertain words appear only inside the receipts' `granite`
  sections (the receipt already holds the document's text) and the note, never in the log.
- **Trace:** every `GRANITE_*` line passes the host's relay (the host's vocabulary test).

### AC-11 · Stored notes are not converted again; `again` and a new version use Granite

- **Verified by:** on instance A, a scanned PDF stored before the Granite variables were set (from a run of the same
  instance without them), the service restarted with them; then `POST /v1/notes/{sha256}/again`.
- **Passes when:** after the restart the stored note keeps its bytes and no `GRANITE_*` unit line is written for it;
  after `again`, the new epoch's note has Granite's items and the earlier epoch's receipt is pruned as today.
- **Trace:** `GRANITE_READ_STARTED` only in the `again` unit.

### AC-12 · The suites, the host vocabulary and the receipt readers

- **Verified by:** `uv run --locked pytest` in the module, with the Docling runtime and, for the worker's own tests,
  the Granite runtime; the host's `PipelineProcess` tests under the repository's rules (`pnpm check`, `pnpm test`);
  `harness_structured.load_receipt`, `publication_map` and `_duplicate_readings` on the AC-4 and AC-5 receipts and on
  unit receipts.
- **Passes when:** no new failure against the baseline recorded before the build; the worker tests skip, and say so,
  where the Granite runtime is absent; `load_receipt` accepts the receipts and their items; `publication_map` gives each
  Granite item of a PDF a top-left box in points; `_duplicate_readings` masks the label and uncertain-words items on
  every kind and, on a picture the page job scan-read, its Granite items, and masks no Granite item of a PDF; the host
  accepts every new key and code; the check reports no error.
- **Trace:** none beyond the tests' own.

### AC-13 · A large picture is scaled to about 2 megapixels before the reading, and the photo still reads in full

- **Verified by:** after the build, a local run of the built worker (no paid call) over the part 8 set by the driver
  `tests/measure/granite_scans/scripts/run_built_worker.py` (new). It renders each PDF page at page scale 2 as the
  Docling worker does, and passes the photo in two forms: as a PNG at its own 1654 × 2339 pixels, larger than the
  image route's frame, as in the measurement; and as the image route's 1448 × 2048 frame, made by the route's own
  `normalize_picture`. It sends each PNG with its digest and follows the measurement's procedure: one warm-up read, the
  process's peak footprint from `/usr/bin/time -l`, the logs kept beside the run. This run calls the worker directly
  and does not pass through the image route, whose raster guard would hold both forms of the photo (part 3, "A known
  limit"; Amendment 3); it proves the size rule and the memory bound, not the route. Also instance A's AC-5 run of
  `photo-1100`, its receipt and log, and unit tests of the size rule and of the box mapping.
- **Passes when:** the photo, scaled to 1219 × 1722 from both forms, reads 96 of its 96 reference words each time; the
  run's peak memory footprint is at most 4.5 GB (decimal; 4.06 GB before the build, with the photo at 1191 × 1684); on
  A the `photo-1100` picture's Granite items have boxes inside the frame's own pixels. Unit tests:
  - 1191 × 1685, 1191 × 1684 and 1224 × 1584 are not scaled;
  - 1654 × 2339 and 1448 × 2048 become 1219 × 1722;
  - 1684 × 2382 becomes 1218 × 1723, and 1224 × 2016 becomes 1129 × 1860;
  - over a sweep of sizes, the product never exceeds `GRANITE_MAX_PIXELS`;
  - on a 1654 × 2339 frame, a stubbed grid point `(0, 0)` maps to the frame's corner and `(256, 256)` to
    `(827, 1169.5)`;
  - the digest the host binds is the original image's.
- **Trace:** `scaled=0` in `GRANITE_PAGE_READ` for every A4 page of the set (1191 × 1685); `scaled=1` for the photo,
  both forms, in the direct run; on A, `GRANITE_PAGE_READ picture=1 outcome=read scaled=0` for `photo-1100`.

### AC-14 · On a page where the OCR found no word, Granite's low-probability words are dropped and only counted

- **Verified by:** before the build, the stored readings of `multi-p6`, `blank` and `no-text` from part 8, on the fine
  route and on auto (`granite-fine-2.json`, `granite-auto-2.json`), scored again with part 5 point 4 by the
  measurement's scripts, and B8 judged again on both; after the build, instance A's AC-4
  run of `multi` (page 6), its note, receipt and log, against the conversion without the Granite variables; unit tests.
- **Passes when:** on `multi-p6` on the fine route the three tokens (0.02, 0.04, 0.43) are dropped and the page's
  outcome is `empty` (on auto it is `empty` already, with no word); B8 as
  amended passes on both routes; on every page of the part 8 set where the OCR found a word, nothing is dropped. On A,
  page 6 ends `empty` or `invalid` with no Granite item, label or list, and its part of the note equals the
  reference's. The route reads page 6 from the Docling worker's render (page scale 2), not the measurement's own render
  (1190 × 1684), so the count on A may differ from 3; it is recorded. Unit tests: a word at 0.79 is dropped and one at
  0.80 kept; a word occurring twice in one unit with probabilities 0.5 and 0.9 loses only its first occurrence; a dropped
  word leaves punctuation and one space (`الدخل 2021/2022` → `/`); an item, list member or row with no word left is
  removed; a table with no word left is removed with its caption; kept ids are not renumbered; a page whose OCR holds
  one word drops nothing; an OCR with only symbols, or that failed, counts as no word; an `unaligned` word on a page
  whose OCR holds no word is dropped, and on a page with OCR words it is kept (Amendment 2); the worker's reply names
  each unaligned word's place (item, unit, occurrence) and gives it no probability; a page with one word at 0.5 and
  one unaligned word, and no OCR word, logs `dropped=2 unaligned=1` (reading A28); the log line carries the counts
  (`dropped`, `unaligned`) and no text.
- **Trace:** `GRANITE_PAGE_READ page=6 outcome=empty dropped=<n>` (or `outcome=invalid`);
  `DOCLING_SCAN_OCR_DROPPED … unread=1 local=3`.

## Scope of change

**May change** (the build's file list, to be sent to the product session before the build):

| File | Change |
|---|---|
| `granite-runtime/requirements.in` (new) | The top-level pins of part 1 |
| `granite-runtime/requirements.txt` (new, after the owner's approval) | The hashed lock |
| `src/memory_os/converters/granite_child.py` (new) | The worker: Metal and weights checks, the private folder of links, the size rule of part 3, the reading, DocLang to items, per-word probabilities; run by path by the Granite interpreter; standard library at import |
| `src/memory_os/converters/granite_route.py` (new) | The settings, the start check and probe, the call under the sandbox with its budget, the PNG checks, the reply's validation, the Kazakh rule, the mapping to items, the cross-check and the uncertain list, the drop rule of part 5 point 4, the off-until-restart state |
| `src/memory_os/converters/docling_comparison.py` | `prepare_office`: the Granite step after `read_office_slots`, the validation and the render without Granite items, the proposals rewrite, the `granite` section of the receipt |
| `src/memory_os/converters/docling_office_trial.py` | `keep_one_reading`: Granite-read pages; the fields of `DOCLING_SCAN_OCR_DROPPED` |
| `src/memory_os/converters/docling_image_trial.py` | `prepare`: the Granite step after `read_units`, its budget, the items and proposals |
| `src/memory_os/harness_structured.py` | `_duplicate_readings`: the label and uncertain-words items, and Granite items of a scan-read picture |
| `src/memory_os/door.py` | The start check and its line; the `granite` step of `MEMORY_OS_FAULT` |
| `src/memory_os/door_steps.py` | Only if the start state must reach the route through it |
| `tests/fixtures/host_vocabulary.json` | The new keys and codes |
| `apps/server/src/PipelineProcess.ts` and its test (repository root) | The host's key forms for the new keys |
| `tests/test_granite_route.py`, `tests/test_granite_child.py` (new), `tests/test_docling_one_reading.py`, `tests/test_docling_image_trial.py`, `tests/test_docling_default.py`, the tests of the fault parser and of `harness_structured` | Unit and worker tests |
| `scenarios/SPEC-115-granite-reads-scans.md`, `scenarios/check_granite_scans.py` (new) | The live check |
| `tests/measure/granite_scans/` | The pages, scripts and report of part 8, and the driver `scripts/run_built_worker.py` of AC-13 |
| `AGENTS.md` (module), `docs/architecture/MAP.md`, `docs/STATE.md` (formats paragraph only), a module decision record | Records |
| `docs/install.md`, `docs/deployment.md`, `docs/development.md` (repository) | "The Granite runtime", the two variables |

**Must not change:** `docling-runtime/requirements.txt` and the current runtime; `docling_structured_child.py`; the
image route's `PINS` and `LAYOUT_OCR`; the office route's worker identity check; the routing decision of
`docling_route.decide` and the fallback classes of SPEC-090; the page model's jobs, egress rules and order; the Harness
outside `_duplicate_readings`; `models.toml` and `model_config.py`; the earlier readers; the pipeline's `uv.lock`.

**Must keep working:** every SPEC-090 criterion and its amendment 2 on an instance without the Granite variables
(byte-equal notes); the trial override; the receipts the Harness reads; the 30-second ready window.

## Open questions

- [non-blocking] 1. On a scanned page both could read, the page model's reading stands and Granite is not asked
  (DEC-086's order). Should Granite's reading stand instead, or both? That is the owner's choice of what the note shows;
  this specification keeps today's order.
- [non-blocking] 2. Should the read-only models page (SPEC-092) name Granite as the local scan reader? Out of scope here.

### Reading 1 · 2026-12-15 · independent Verifier (Opus) · 7 blocking, 20 non-blocking

Corrected in the text:

- B1 guard noise: part 5 point 3 folds look-alikes and ignores spaces inside a span; AC-6 has both unit cases; Facts
  give the simulation (16 of 20 caught, 3.4 % right words listed).
- B2 item kinds: part 3 step 6 maps to `ITEM_KINDS` forms (grouped list, caption with `caption_for`, code, the other
  kinds as paragraphs); step 7 validates before render and renders again without Granite items if a render still
  raises; unit cases in AC-4.
- B3 blank page: Facts record the fine route's malformed DocLang; the outcome table calls it `invalid`; AC-4 accepts
  `empty` or `invalid` on A and derives B's lines from `office.slots`; step 1 admits a slot the page model abstained
  on; B8 runs both routes.
- B4 image route: the Granite step runs after `read_units`, with its own budget under the attempt deadline (since
  reading 2: less 20 s, the kill at the budget plus 10 s, `granite_no_time` under 15 s); instance E and AC-5 check it.
- B5 the Harness: part 5 "What the Harness reads"; `harness_structured.py` (`_duplicate_readings` only) is in "May
  change"; AC-12 checks it.
- B6 `DOCLING_SCAN_OCR_DROPPED`: step 9 defines `pages`, `local`, `items`, `unread`.
- B7 AC-4 compares the native and mixed pages per page without headings paths and offsets, and `multi` puts them
  first.
- Non-blocking, taken: N1 Kazakh claims (Facts), N2 probe without imports (part 4, AC-3), N3 import time without
  torch (Facts, AC-1), N4 private folder of links (part 1), N5 OCR baseline in the pinned runtime (part 8), N6 B5
  expected to fail (Facts, part 8), N7 the Docling alternative to the product session before the lock (part 1, open
  question 2, since answered), N8 `pages` after the Kazakh rule and the outcomes of `GRANITE_READ_FINISHED` (part 7), N10 AC-2's
  search scope, N11 AC-8, N12 `FAULT_FIRED` (part 6, AC-7), N13 boxes for search (step 6, AC-12), N14 PNG checks and
  why no re-render (step 4), N15 the added proposal's place (step 8), N16 the fine route's box and the grid (Facts),
  N17 the 2B without an MLX form (part 9), N18 no machine in the report (part 8; the task's pointer outside the
  repository is restated), N19 the worker's environment (part 4), N20 AC-9 warm and cold.
- Non-blocking, taken in part: N9 importance. The inverted rule is gone, but `GRANITE_READ_FINISHED` stays at 8 for
  every outcome rather than 9 for a failure: a Granite failure is a recovered problem (the pages keep their OCR text),
  which the [logging rules](../architecture/LOGGING.md) put at 7 to 8; the runtime turned off is a decision and stays at 9 on
  `GRANITE_RUNTIME_CHECKED`.

### After reading 1 · 2026-12-15 · the product session's additions

- The runtime without `docling` is confirmed (former open question 2, answered); part 1 records why Docling 2.159 with
  its V2 preset was not chosen and that docling-core keeps Docling as the route of decision 350.
- The owner decided to measure the 2B before the build. Part 9 is no longer a stop point: it sets `GRANITE_MODEL` and
  `GRANITE_KAZAKH` by a measured rule. Part 3 step 2 classes a Kazakh-bearing page from its OCR letters before the
  reading (the language hint and `GRANITE_LANGUAGES` are gone); part 8 adds three pages and bar B10; AC-8 is rewritten.
  These changes have not been read yet.

### After the 2B measurement · 2026-12-15

- Part 9 records the measured choice: the 500M, with Kazakh-bearing pages on the OCR; the 2B's weights table path is
  dropped, and a later switch needs a new measurement and the product session's word.
- Part 3 step 2 counts Kazakh words (at least 3 and at least 2 % of the Cyrillic words), in place of the earlier letter
  count; the report's proposal of 5 % is not taken, for the reason given there.
- `kk-small` and `ru-kk-mix` join the part 8 set; `ru-kk-lines` is a full page and `ru-kk-names` names two.
- Read by reading 2.

### Reading 2 · 2026-12-15 · independent Verifier (Opus) · 1 blocking, 13 non-blocking

- Blocking, the picture route's kill time: step 3 now sets, for both routes, a budget of the deadline less 20 s, no
  page started with under 15 s left, the kill at the budget plus 10 s, and no worker under 15 s; the picture route uses
  it with the attempt deadline. AC-5's stub never returns and is killed.
- Taken: N1 (`оку` is caught, only `сагат` escapes); N2 (the OCR's Russian figures corrected); N3 (part 6 names the
  constants); N4 ("What we build" says Kazakh-bearing pages keep their OCR text); N5 (tokens counted each time, a
  Cyrillic word defined; `ru-kk-lines` at ≥ 300 Russian words with two short Kazakh lines); N6 (15 s per page); N7 (step
  7 uses the route's `MARKER` and `TEXT_MARKER`); N8 (AC-8's wording); N9 (speed is not a reason against the 2B); N10
  (part 1 keeps the caveat on Docling's engine with the drafter off); N12 (instance E's timeout is the Docling time
  plus about 12 s); N13 (the import time with torch).
- N11 needs no change: part 8 already requires the package versions of every run.

### Ready · 2026-12-15 · the reading Verifier (Opus)

The Verifier of readings 1 and 2 checked the corrected lines of reading 2's one blocking finding (the picture route's time rule, part 3 step 3, AC-5) and the edits around it, found no new contradiction, and marked the specification ready. Findings corrected across the two readings: 8 blocking (7 in reading 1, 1 in reading 2) and 32 non-blocking taken in whole or in part.

### Reading of Amendment 1 · 2026-12-15 · Verifier (Opus) · 4 blocking, 12 non-blocking

The sixteen findings A1 to A16 were answered in the text (list below) and are removed by the check of the
corrections of 2026-12-15; the figure check and the verdict of this reading stay as they were written.

The amendment's other figures match REPORT.md, "Part 8 measurement" and "Verification of part 8":

- B4: 5 substitutions in the set, at probabilities 0.37 to 0.69, all listed, all on Kazakh-bearing pages; 0 on the
  routed pages.
- The router: 24 pages read; 2053 against 2074 of 2168 words; 12 substitutions against 5.
- The threshold: 2.34 % and 1.74 %. B10: 9 words, 2.77 %; 2 words, 1.96 %.
- Footprint: 4.96, 4.95 and 4.06 GB. The photo: 1654 × 2339 px, 3.87 Mp, read 96/96.
- `multi-p6`: 0.0221, 0.0376 and 0.4301.

The amendment does what the product session approved: B4 is counted over the routed pages, with the change and the
earlier result stated; inputs are scaled with AC-13's free re-measure at 96/96; words are dropped without a witness,
with only their count logged and `multi-p6` re-scored. Its rules agree with the Kazakh rule, the one-reading rule and
AC-6, apart from A3 and A8 to A10. Verdict: ready once A1 to A4 are fixed. Because of A1, the restored parts 1 to 3 must
be read again.

Corrected in the text (Architect, 2026-12-15):

- A1, corrected by the Orchestrator: lines 46 to 283 of the ready text restored from a transcript copy, with the
  amended router paragraph and "The size of the input" kept in part 3. The Architect's later edits are exact, unique
  replacements only.
- A2, corrected: part 3 "The size of the input" takes one pixel off the longer side in a loop until the product fits,
  and gives the loop. AC-13 adds 1224 × 2016 → 1104 × 1816 and a sweep.
- A3, corrected: part 5 point 2 returns each word's place (item, text unit as text, member or cell, and the
  occurrence's ordinal). Point 4 says what a text keeps after a drop (punctuation stays, whitespace collapsed,
  `multi-p6` → `/`).
- A4, corrected: part 8 "Measured on 2026-12-15" gives the gate for each amended bar. B4 passes (0 on routed pages);
  B8 is decided by AC-14's re-score before the build; B9 passes on the 4.06 GB run with the scaled photo, and AC-13
  confirms it after the build. The stale "measured again" sentence is replaced.
- A5, corrected: the amendment quotes B8's and B9's earlier wordings.
- A6, corrected: 1828 to 1909 MiB (`no-text`).
- A7, corrected: "the 15 pages with text", with `blank` and `multi-p6` named.
- A8, corrected: point 4 defines "holds no word" (tokenization, every OCR item before DEC-086's drop, a failed or
  empty OCR, the image route's symbols-only case).
- A9, corrected: the `empty` row, and the note that `GRANITE_PAGE_READ` gives the host's final outcome.
- A10, corrected: the caption of a removed table is removed; ids and members are not renumbered.
- A11, corrected: point 4 and the amendment say the risk is accepted.
- A12, corrected: the image route's frame for `photo.jpg` is 1448 × 2048 (`visual_child.normalize`, run by the
  Architect on the page), over the limit, so `scaled=1` holds. AC-14 writes `dropped=<n>` and accepts `invalid`,
  because the route renders page 6 itself.
- A13, corrected: AC-13 names the driver `tests/measure/granite_scans/scripts/run_built_worker.py`, and the scope lists
  it.
- A14, corrected: the larger-than-A4 effect is recorded as a known, unmeasured limit (A3 at about 102 dpi).
- A15, corrected: "to within one scaled pixel".
- A16, corrected: the Facts' 0.70 figures are marked first-round, and the receipt key is `dropped` in
  `office.granite.pages` or `image.granite.pictures`.

### Check of the corrections to Amendment 1 · 2026-12-15 · Verifier (Opus) · 1 blocking, 5 non-blocking

Checked: the corrected lines (`git diff 740f04a 49707d6`) against A2 to A16, and the restore of A1. Each of A2 to A16
is answered in the text. The size loop's figures hold when recomputed: 1654 × 2339, 1448 × 2048 and 1684 × 2381 give
1191 × 1684; 1224 × 2016 starts at 1104 × 1818 and ends at 1104 × 1816 (2,004,864 ≤ 2,005,644); a sweep of sizes never
exceeds the limit. The photo's image-route frame is 1448 × 2048 (`normalize_picture` run on `photo.jpg`). The
restored lines 1 to 283 equal the transcript copy of the ready text except `status`; lines 284 to 301 differ only by
the amended router paragraph and "The size of the input"; the copy's lines 1 to 45 equal the amended file that A1
read, and everything after `**The reading itself.**` is unchanged from it. The section headings equal the ready
text's, with AC-1 to AC-14 present. The lock compiled on 2026-12-15 (outside the repository) has 81 packages, the five
pins, no torch and no PDF library. Findings corrected: A1 to A4 blocking and A5 to A16 non-blocking, 16 in all.
Verdict: not ready until A17 is answered.

The six findings A17 to A22 were answered in the text (list below) and are removed by the readiness check of
2026-12-15.

Corrected in the text (Architect, 2026-12-15):

- A17, corrected by fix (a) through the constant, the Orchestrator's choice: `GRANITE_MAX_PIXELS` = 2,100,000. Every A4
  page of the set (1191 × 1685), a true A4 page and US Letter at 144 dpi stay unscaled, so B1, B2, B4 and B7 hold as
  measured. Every example is recomputed with the loop: the photo and its 1448 × 2048 frame → 1219 × 1722; A3
  1684 × 2382 → 1218 × 1723; Legal 1224 × 2016 → 1129 × 1860. B9's gate says the 4.06 GB run scaled only the photo,
  to 1191 × 1684. AC-13 re-measures the photo at 1219 × 1722 in both forms, with the trace `scaled=0` for the set's A4
  pages and `scaled=1` for the photo. The amendment's item 2 records the first limit and why it was raised.
- A18, corrected: the aspect ratio is kept up to the loop's few pixels (at most 15 in a sweep); boxes are unaffected
  because the whole frame maps onto the whole resized frame.
- A19, corrected: one Arabic word and two numbers, three tokens, in point 4, part 8 and the amendment.
- A20, corrected: part 1 cites the Orchestrator's compile error and `du -sh` of 2026-12-15, both recorded in T-146's
  Evidence, says the lock's comment states the deployment target, and AC-1 records the size at install.
- A21, corrected: AC-13 passes the photo at 1654 × 2339, "larger than the image route's frame, as in the
  measurement", and also as the 1448 × 2048 frame.
- A22, corrected: AC-14 re-scores the fine and auto stored readings and judges B8 on both.

### Ready after Amendment 1 · 2026-12-15 · the reading Verifier (Opus) · 0 blocking, 2 non-blocking

The Verifier of Amendment 1 checked only the lines corrected for A17 to A22 (`git diff 6152e52 a329068`). Each is
answered, and none adds a contradiction.

- **The size loop under 2,100,000, recomputed:**
  - 1654 × 2339 and 1448 × 2048 start at 1219 × 1723 and end at 1219 × 1722 (2,099,118).
  - A3, 1684 × 2382, is 1218 × 1723 (2,098,614).
  - Legal, 1224 × 2016, is 1129 × 1860 (2,099,940).
  - 1191 × 1685, 1191 × 1684 and 1224 × 1584 are not scaled.
  - A3 is read at about 104 dpi and Legal at about 133. A sweep of sizes never exceeds the limit.
- **B9.** The run "The photo at the raised limit" (REPORT.md; `runs/time/granite-fine-photo1219.time`; raw run
  `part8-fine-photo1219.json` outside the repository) read every input at the size the rule gives: 20 pages at their
  own 1191 × 1685 or 1190 × 1684, the photo at 1219 × 1722, the largest input 2,099,118 pixels. It satisfies B9's
  amended wording:
  - peak footprint 4,065,282,664 B (4.07 GB);
  - load 1.38 s;
  - median 1.53 s and maximum 4.24 s over the 21 pages with text;
  - at most 1175 tokens on a page.

  The photo reads 96 of 96 words, recomputed with `score_part8.py`'s own functions. B9's gate may cite this run.
- **AC-14.** The auto readings it now names hold `multi-p6` as `empty`, with no words.
- **Part 1.** Its lock figures match T-146's Evidence and the compiled lock: 81 packages, the five pins, no torch, no
  PDF library.

Findings corrected across the reading and the checks of Amendment 1: 5 blocking (A1 to A4, A17) and 17 non-blocking
(A5 to A16, A18 to A22). The specification is ready. The two non-blocking points below are wording only and change
no code or criterion.

- [non-blocking] A23. The part 3 example table and the B9 bullet give the size wrongly for `photo-pdf`.
  - The table's first row puts `photo-pdf` at 1654 × 2339. The B9 bullet and Amendment item 2 have AC-13 measure the
    photo "on the PDF route".
  - `photo-pdf` is an A4 page. It renders at 1191 × 1685 and is not scaled; the run above confirms this.
  - AC-13 itself is right: the photo goes as a PNG at its own pixels and as the 1448 × 2048 frame.
  - Fix: name the PNG at its own pixels in place of `photo-pdf` and the PDF route. The B9 bullet can now cite the
    1219 × 1722 run, in place of "rests on a copy smaller".
- [non-blocking] A24. "At most 15 in a sweep of sizes" depends on the sweep. A sweep of widths 300 to 6000 and heights
  up to 12,000 trims up to 19 pixels, on thin images such as 300 × 11,129. "A few pixels, more on very long thin
  images" would be exact.

### Reading of Amendment 2 · 2026-12-15 · Verifier (Opus) · 4 blocking, 6 non-blocking

Read: the whole of Amendment 2 and its changes (`git diff HEAD~1 HEAD`, 569bf04), against the rest of the text. The
implementer's uncommitted code was ignored.

**What checks out.** Rulings 1, 2, 5 and 6 are written consistently in part 3, part 4, parts 5 to 7 and the criteria.
- The fold list holds 14 letters, all Cyrillic.
- AC-6's new `Кnоwlеdgе` is Cyrillic `К о е е` with a Latin `n`.
- The stored `mix` reading has `Кпоwlеdgе` (Cyrillic `п`) on the OCR and `Knowledge` from Granite, as the text says.
- The measurement's reader counts a reply as `truncated` only at the token limit without the stop string
  (`granite_reader2.py`), as ruling 2 says.

**The Architect's three decisions:**
1. Confirmed: after a failed or timed-out call no later call is made, and earlier calls' pages keep Granite. Part 4
   and part 3's `NoLogprobs` sentence still say otherwise (A25).
2. Confirmed: one STARTED and one FINISHED line per file. The FINISHED line names the failing call's outcome and
   reason. Its counters across calls are not yet defined (A30).
3. Confirmed: a later call not started for lack of time ends the file `outcome=done`, with those pages `not_started`.
   This agrees with `granite_reason=-` when done, and with `granite_no_time` when the first call is not started.

The ten findings A25 to A34 were answered in the text (list below) and are removed by the readiness check of
2026-12-15.

Verdict: not ready until A25 to A28 are fixed.

**Corrected in the text** (Architect, 2026-12-15, on the Orchestrator's rulings; every finding taken):
- A25: part 4, "The fallback", and the note under part 3's outcome table now say "every candidate page of that call,
  and of every call not made, keeps its OCR text"; pages read by earlier calls keep Granite's reading. AC-4's
  `NoLogprobs` case is now in the second call and checks both halves.
- A26: part 3 step 3 fixes the file's time once, when the file's first call is about to start: file end = now +
  min(setting, deadline − now − 20 s). Each call's budget is the file end less now; no call starts with under 15 s to
  the file end; the kill is at the call's budget plus 10 s. A call that ran out of its budget ends the file's calls, and
  a `not_started` page is never sent again. `budget_ms` is the file's time (part 7). AC-4 has the cases.
- A27: part 4 now says how the host recognises a missing or unrunnable interpreter, since it starts `sandbox-exec`:
  the start check's test before every call, and `sandbox-exec`'s `execvp()` failure (exit 71). Either is
  `granite_runtime_unavailable`. An OS error raised in the host itself is `os_error`. AC-7's stubs go through
  `sandbox-exec`, with one interpreter removed after the start check.
- A28: part 5 point 2 says the worker returns each unaligned word with its place and no probability; point 4 counts
  the unaligned words it drops in `dropped`, and `unaligned` stays a separate count on every page (part 7, AC-14).
- A29: every candidate page gets one `GRANITE_PAGE_READ`, with `failed` or `timeout` for a failed call's pages and
  `not_started` for a call not made (part 3, a new table row; part 7; AC-4).
- A30: over several calls `GRANITE_READ_FINISHED` sums `count` and the calls' `duration_ms` and takes the highest
  `peak_mib` (part 7, AC-4).
- A31: the image route says one call suffices because a conversion decodes at most 16 pictures (`MAX_DECODES`).
- A32: the outcome table says every stored page of the measurement ended by the stop string, so no bar exercised the
  new `read` case.
- A33: `GRANITE_PAGE_READ` carries `class` for a page whose reading raised (part 3, part 7, AC-4).
- A34: part 4 says the worker imports `mlx`, `mlx_vlm` and `docling_core` inside the handler that writes its reasons;
  AC-7 has a stub without `mlx_vlm`.

### Ready after Amendment 2 · 2026-12-15 · the reading Verifier (Opus) · 0 blocking, 1 non-blocking

The Verifier of Amendment 2 checked only the lines corrected for A25 to A34 (`git diff 2896cdf e0f5204`). Each is
answered, and none adds a contradiction. The implementer's uncommitted code was ignored.

- **Time.** The file's end is at most the deadline less 20 s. A call's kill, at its budget plus 10 s, therefore still
  comes at least 10 s before the deadline. A call that ran out of its budget leaves under 15 s to the file's end, so
  "it ends the file's calls" agrees with "no call under 15 s". The image route's single call follows the same formula.
- **Fallback.** Part 4, the note under part 3's outcome table, part 7 and AC-4 now agree: the failed call's pages and
  the pages of calls not made keep the OCR, and earlier calls' pages keep Granite's reading.
- **The interpreter.** The check before each call and `sandbox-exec`'s `execvp()` failure (exit 71, as checked on
  this Mac) are both `granite_runtime_unavailable`. AC-7's stubs go through `sandbox-exec`. An OS error raised in the
  host itself is `os_error`.
- **Unaligned words.** Point 2, point 4, part 7 and AC-14 agree: each unaligned word has a place, the words dropped
  are counted in `dropped`, and `unaligned` is counted separately (`dropped=2 unaligned=1`).
- **A29 to A34** are taken as proposed. Amendment 2's own items 3 and 7 keep the first rulings as history, and its
  closing paragraph points to the corrections.

Findings corrected in the reading of Amendment 2: 4 blocking (A25 to A28) and 6 non-blocking (A29 to A34), 10 in
all. The specification is ready.

- [non-blocking] A35. Since A29, every candidate gets a `GRANITE_PAGE_READ` line. The outcome table gives a page
  `failed` or `timeout` when its call "failed or timed out". It does not name the page outcome when the file ends
  `outcome=unavailable`. Such files are: C's metal fault, a weights mismatch, `module-missing`, an interpreter found
  missing before the call, or a file sent nothing because Granite is off. The obvious reading: a call that started and
  ended `unavailable` gives its pages `failed`, and a call not made, the check before it included, gives `not_started`.
  Saying so would fix AC-7's traces for C and D.

### Reading of Amendment 3 · 2026-12-15 · Verifier (Opus) · 0 blocking, 3 non-blocking

Read once: Amendment 3 and its changes (`git diff 87c9e78 6c77987`), against the rest of the text and the code at
`HEAD`. The implementer's uncommitted code and scenario files were ignored.

- **The guard's arithmetic matches `raster_bytes` at `HEAD`.** The rule is `RASTER_EDGE` 5200 and `RASTER_AREA`
  16,000,000 on `ceil(side × scale)` at scales 1 to 3, with the per-attempt sum under `RASTER_BYTES` 300,000,000.
  - The edge gives 5200 / 3 = 1,733 pixels. The area gives 16,000,000 / 9 = 1.78 Mpx, and binds before the byte
    bound, which works out to 2.68 Mpx.
  - `photo-1100` passes: 3300 × 4668 = 15,404,400, and 191,699,200 bytes.
  - The frame 1448 × 2048 is held (4344 × 6144 = 26,689,536 at scale 3), and so is 1654 × 2339.
- **The held line.** A `ValueError` from the guard becomes `ComparisonError("scope", …)` in `prepare`. `door_steps`
  logs that as `DOCLING_FALLBACK stage=… reason=docling_<fallback> docling_reason=<code>`. This agrees with the
  amendment's trace.
- **The full-size photo is no longer expected through the route.** Nothing else in the parts or the criteria expects
  Granite to read it on the image route: part 10, AC-5 and AC-13 now treat it as held or as a direct call.
- **AC-5 and AC-13 agree.** AC-13 runs the worker directly and so proves the size rule and the memory bound. AC-5
  proves the route on `photo-1100`, `scaled=0`. Instance E's budget is still under 15 s: the attempt deadline is about
  12 s after Docling, less the 20 s margin.
- **`check_failed` and the per-call work folder** are consistent with part 4's start reasons, part 1 and AC-3.

There is no blocking finding, so the specification is ready again. Findings recorded: 0 blocking, 3 non-blocking.

- [non-blocking] A36. "What we build" still says that a standalone photographed page "is read the same way". Since
  Amendment 3, that holds only within the image route's raster limit: a frame up to 1,733 pixels on its longer edge
  and about 1.78 Mpx. A typical phone photo is not read by Granite. This is what the owner reads first. It should
  name the limit and point to part 3's "A known limit".
- [non-blocking] A37. Because the guard holds every frame over about 1.78 Mpx, no frame on the image route ever
  exceeds `GRANITE_MAX_PIXELS` (2.1 Mpx). The size rule acts only on PDF pages larger than A4 or Letter, and on direct
  calls. Two places still read as if a route frame were scaled:
  - Part 3's example row "The photo's frame on the image route … 1448 × 2048 → 1219 × 1722", and AC-13's title.
  - The B9 bullet of part 8, which still says AC-13 re-measures the photo "on the PDF route and as the image route's
    1448 × 2048 frame". This is A23, still open. AC-13 now says its run bypasses the route, and `photo-pdf` renders at
    1191 × 1685, unscaled.

  Mark the frame row as reached only by a direct call, and reword the B9 bullet.
- [non-blocking] A38. Three new figures have no source in the tree, REPORT.md or T-146's Evidence:
  - Amendment 3 item 4: AC-13's direct run "96 of 96 words, 3.41 GB peak". The latest recorded run is 4.07 GB, the
    1219 × 1722 run of 24 inputs.
  - The stand's figures for `photo-1100`: Granite about 1.9 s and Docling about 5.1 s.

  Record their runs in T-146's Evidence, or drop the figures until AC-13 and AC-5 record them. Instance E measures
  the Docling time itself at run time.

## Amendment 1 · 2026-12-15

**Why.** The part 8 measurement ran on the realistic set and was verified (REPORT.md, "Part 8 measurement
(SPEC-115), 2026-12-15" and "Verification of part 8"). Two bars failed as written, B4 and B9, and one new risk appeared
on a noisy blank scan. Read literally, "After the measurement" of part 8 means nothing is built. On 2026-12-15 the
product session approved three corrections (relayed, translated) as finishing T-146, not as a new feature. Per
`methodology/08-specification.md`, "Changing a ready specification", the status is back to `draft` until a Verifier
reads the changes; acceptance is repeated only for what changed: part 1 (the lock's compile and size), part 3 ("The
density router", "The size of the input", the outcome table), part 5 (point 2's word places, the threshold, point 4),
parts 6 to 8, AC-4, AC-5, AC-6, AC-9 and the new AC-13 and AC-14.

1. **B4 changes after the measurement, and this says so plainly.** The earlier wording was "At most 2 in the set, each
   of them in its page's uncertain list". Its result was 5 substitutions in the set, against a limit of 2, so B4
   failed. All five are garbled Kazakh words on Kazakh-bearing pages, which part 3 step 2 keeps on the OCR: `dense`
   once, `kk-small` twice, `ru-kk-lines` once and `kk-ru-mixed` once. All five are in their page's uncertain list, at
   probabilities 0.37 to 0.69. There are 0 substitutions on the 15 pages with text that the route sends to Granite
   (it also sends `blank` and `multi-p6`, which have no reference words). The new B4 counts only the pages the route
   sends to Granite, and still reports the whole set's count.
2. **B9: pictures are scaled to about 2 megapixels before the reading.** B9's earlier wording was "Median ≤ 4 s and
   maximum ≤ 10 s per page warm, load ≤ 3 s, peak footprint ≤ 4.5 GB (decimal), the most tokens on any page ≤ half of
   `GRANITE_MAX_TOKENS`"; its limits are unchanged, and the row gains "every input scaled as part 3 'The size of the
   input' says". Its footprint limit, 4.5 GB, failed at 4.96 GB (4.95 GB on the rerun with logs kept). The cause is
   one input: the photo read at its own 1654 × 2339 pixels (3.87 megapixels; MLX peak 2463 MiB, against 1828 to
   1909 MiB on every other input, the highest being `no-text` at 1200 × 1600). With a
   copy scaled to 1191 × 1684, the same scale a PDF page gets at 144 dpi, the photo reads 96 of 96 words and the run
   peaks at 4.06 GB; that run scaled only the photo. The new rule is part 3, "The size of the input": the scaling
   happens in the worker, the host's binding is unchanged, and boxes map back to the picture's own coordinates by the
   whole-frame mapping. Its limit, `GRANITE_MAX_PIXELS` = 2,100,000 (about 2.1 Mp; the product session approved
   "about 2 Mp"), was first set at 2,005,644 (1191 × 1684) and raised after the check of the corrections (A17): PDFium
   renders the set's pages at 1191 × 1685, one row over the first limit, so the first limit would have resampled 16 of
   the 24 measured inputs. Under 2,100,000 every A4 and US Letter page at 144 dpi stays unscaled, as measured, and the
   photo becomes 1219 × 1722. AC-13 re-measures the photo at that size after the build, as a local run with no paid
   call, on the PDF route and as the image route's 1448 × 2048 frame, and requires 96 of 96 and a footprint of at most
   4.5 GB.
3. **Blank page: low-probability words without an OCR witness are dropped.** On the fine route the noisy blank scan
   `multi-p6` gave outcome `read`, with `الدخل 2021/2022`: one Arabic word and two numbers, three tokens at
   probabilities 0.02, 0.04 and 0.43. The
   cross-check could not list them, because the OCR had no words. The earlier text said that no word is ever removed.
   Now part 5 point 4 drops, on a page whose OCR holds no word, every Granite word under `GRANITE_THRESHOLD`; the log
   carries only the count. B8's earlier wording was "The blank page and `no-text` give outcome `empty` or `invalid` and
   add no word, on both routes"; it passed in that wording. B8 now adds `multi-p6`, and AC-14 checks it before and
   after the build. A made-up word at 0.80 or above on a page with no OCR witness stays, unmarked; none occurred in
   the set, and this risk is accepted.
4. **Constants measured by part 8** are written into the text: `GRANITE_ROUTE = "fine"`, `GRANITE_THRESHOLD = 0.8`,
   `KK_MIN_WORDS = 3`, `KK_MIN_SHARE = 2 %`. `GRANITE_MAX_PIXELS` is new.
5. **The lock, from its compile** (part 1). mlx 0.32.5 has no macOS 13 wheels, so the lock compiles with
   `MACOSX_DEPLOYMENT_TARGET=14.0`. The set is 81 packages, with no torch and no PDF library, and the installed
   runtime is 1.0 GB. macOS 14 is the floor. Sources: the Orchestrator's compile and install of 2026-12-15, recorded
   in T-146's Evidence.

## Amendment 2 · 2026-12-15

**Why.** The build of this specification is committed. Its two code reviews (Opus and Sonnet) found seven points the
code could not settle from the text. The Orchestrator ruled on each on 2026-12-15. Per
`methodology/08-specification.md`, "Changing a ready specification", the status is back to `draft` until a Verifier
reads the changes. Acceptance is repeated only for what changed: part 3 (step 3, the outcome table), part 4 (the
worker's reasons, the fallback), part 5 (points 2, 3 and 4), parts 6 and 7, AC-4, AC-6, AC-7 and AC-14.

1. **AC-6's look-alike example.** AC-6 used `Кпоwlеdgе`, whose Cyrillic `п` is not in part 5's fold list. The code and
   the part 8 measurement fold exactly those 14 letters, and B6 was measured with them, so the list stays as
   measured. The example becomes `Кnоwlеdgе`, with a Latin `n`. The text now says plainly that `п` against `n` is not
   folded, so on the `mix` page the OCR's `Кпоwlеdgе` against Granite's `Knowledge` is listed as uncertain: noise, not
   harm.
2. **`read` without the stop string.** The table said `read` needs DocLang's stop string. The measurement's reader
   accepted a reply that ended without `</doclang>`, under the token limit, when it deserialized, and every bar was
   measured under that rule. The table now says so.
3. **Pages per call.** The worker refuses more than 64 pages (`PAGE_LIMIT`), and the text set no cap. Now the host sends
   at most `GRANITE_PAGE_LIMIT` (64) candidates per call, in page order, and makes further calls within the file's
   budget. Each call has its own budget from the time left, and a call under 15 s is not started: its pages and the
   rest end `not_started`. After a failed call none follows, and the pages earlier calls read keep their reading. The
   last two rules are the Architect's, needed to make the ruling complete.
4. **Words without a probability.** These are words the worker could not place on its tokens, counted as `unaligned`.
   On a page whose OCR holds no word (part 5 point 4), an unaligned word is dropped like one under the threshold,
   since there is no evidence either way. Elsewhere it is listed only when the cross-check disagrees. `unaligned` is
   logged on `GRANITE_PAGE_READ`.
5. **Log reasons.** The worker's failure classes reach the log as `granite_reason=granite_worker_failed` plus
   `class=<code>`, as the [logging rules](../architecture/LOGGING.md) require: `load_failed`, `input_invalid`, `no_logprobs`, `os_error` or
   `worker_<Class>`. A worker that reports a missing module (`ModuleNotFoundError` in the runtime) is
   `granite_runtime_unavailable` and turns Granite off.
6. **A failure on one page.** The page is marked `invalid` and the worker goes on to the next page. Only missing
   log-probabilities (`NoLogprobs`) stay fatal to the call, because the guard needs them.
7. **OS errors on the call.** Only a missing or unrunnable interpreter (`FileNotFoundError`, `PermissionError`) is
   `granite_runtime_unavailable`. Any other OS error is `granite_worker_failed` (`class=os_error`) and turns nothing
   off.

The reading of this amendment (above, "Reading of Amendment 2") found four gaps in rulings 3, 4 and 7 and their
consequences. The corrections are listed there under "Corrected in the text". In short: the file's time is fixed once
and each call takes what is left; a call that failed, timed out or ran out of its budget ends the file's calls; the
host recognises a missing interpreter by a check before each call and by `sandbox-exec`'s `execvp()` failure, not by
an exception; unaligned words carry their place and count in `dropped` when dropped.

## Amendment 3 · 2026-12-15

**Why.** The live check found that the measured photo never reaches Granite on the image route. The route's existing
raster guard (`raster_bytes` in `docling_image_trial`, SPEC-090) runs on the normalized frame at scales 1, 2 and 3 and
holds a frame whose scale-3 raster exceeds 5,200 pixels on an edge or `RASTER_AREA` (16,000,000) in area: in effect
a frame over 1,733 pixels on its longer edge or about 1.78 megapixels. The `photo` (1654 × 2339) and its frame
(1448 × 2048) are held, and so is a typical phone photo. They end `DOCLING_FALLBACK stage=scope reason=docling_held
docling_reason=comparison_image_raster_limit` and take the earlier route. The same photo scaled to about 1,100
pixels wide went through Docling, and Granite read it on a stand (`outcome=read scaled=0`, about 1.9 s; Docling about
5.1 s). The product session decided on 2026-12-15 (relayed, translated): check AC-5 on a picture within the raster
limit, and record as a known limit that larger pictures take the earlier route. Today that means the picture model,
so they are not lost; they just do not reach Granite. Phone photos are a candidate for the owner after the volume
run, not now: they would be a new path under the current freeze. Per `methodology/08-specification.md`, "Changing a
ready specification", the status is back to `draft` until a Verifier reads the changes. Acceptance is repeated only
for what changed: part 3's image-route paragraph, parts 1 and 4, part 10, "Out of scope", AC-3, AC-5 and AC-13.

1. **The known limit.** Part 3 has a new paragraph, "A known limit: larger pictures never reach Granite", and "Out of
   scope" names it. The raster guard is not changed.
2. **AC-5 and the live check's input.** The corpus gains `photo-1100`: the `photo` scaled to 1100 × 1556 (1.71
   megapixels) as a JPEG, whose scale-3 raster (3300 × 4668) is under `RASTER_AREA` and the edge bound. Its digest is
   frozen in the driver like the others. Instances A and E read it in place of the full-size photo. The full-size
   `photo` stays on A as an expected `held` case: the `DOCLING_FALLBACK` line above, the earlier route's note, and no
   `GRANITE_*` line. Its Granite reading is `scaled=0`, since 1.71 megapixels is under `GRANITE_MAX_PIXELS`.
3. **Instance E.** Its timeout is the measured Docling time of `photo-1100` (about 5.1 s) plus about 12 s.
4. **AC-13 stays as it is.** It runs the worker directly on the photo in both forms (measured: 96 of 96 words, 3.41 GB
   peak). The text now says that this run does not pass through the image route, so it proves the size rule and the
   memory bound, not the route. On A, AC-13's box check and trace refer to `photo-1100`.
5. **Two code facts from the build's third round, now in the text:**
   - `check_failed` in part 4's list of start reasons: when the service's start check raises an unexpected error,
     the log reads `GRANITE_RUNTIME_CHECKED outcome=unavailable reason=check_failed`, the route is reset and stays
     off until restart, and the service starts. AC-3 has a unit test for this.
   - The work folder (part 1): the host makes one work folder per call, mode 700, under the instance's `docling/`
     folder, and names it in the request. The worker makes its folder of links to the eight weight files inside it.
     The host removes it after the call. AC-3 has a unit test for this.

The scenario file `scenarios/SPEC-115-granite-reads-scans.md` and its driver follow part 10 as amended. They are not
part of this record, and their writer updates them.

## Amendment 4 · 2026-12-15

**Why.** Amendment 3's known limit ("larger pictures never reach Granite") ends: [SPEC-118](SPEC-118-a-picture-over-the-raster-limit-is-read-at-a-lower-ocr-scale.md) reads a picture's
frame at a lower OCR scale where the image route's raster guard needs it, so a picture of any normalized size, a phone
photo included, is read by Docling and reaches Granite under this specification's rule, which does not change (the
product session's decision of 2026-12-15, recorded in SPEC-118 part 5 with its figures: on small print in a photo
Granite 0.949 of the words against the OCR's 0.995, on a screenshot 0.999 against 0.990; routing photos to the OCR is
the owner's question after the volume run, DEC-102). Nothing of this specification's code changes; this amendment
corrects the text that SPEC-118 made untrue.

1. Part 3's paragraph "A known limit: larger pictures never reach Granite" and its line in "Out of scope" no longer
   hold.
2. AC-5's "Passes when", its Trace and Amendment 3's item 2 read, for the full-size `photo` (frame 1448 × 2048): it is
   read by Docling at the OCR scale 2.322 (`PICTURE_OCR_SCALED smallest_scale=2.322`) and by Granite
   (`GRANITE_PAGE_READ picture=1 outcome=read scaled=1`, since 2.97 megapixels is over `GRANITE_MAX_PIXELS`), with no
   `DOCLING_FALLBACK` line, and no longer "held by the raster guard". `no-text` (1200 × 1600, also over the old limit)
   is read too and ends with SPEC-118 part 4's line "No text could be read from picture 1."; it still has no
   `GRANITE_*` line, since the OCR found no text in it. `ru-plain` is read, not held. `photo-1100` stays in the
   corpus and on instance E, whose timeout was measured on it; instance E's remark that the full-size photo "would be
   held by the raster guard before Docling" no longer holds, and E keeps `photo-1100` for its measured time.
3. SPEC-118's change is accepted by its own task, T-159, whose live check reads a phone photo through Granite. The
   scenario file `scenarios/SPEC-115-granite-reads-scans.md` and its driver follow these readings.
