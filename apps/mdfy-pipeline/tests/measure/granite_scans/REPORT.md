# Granite Docling V2 500M (MLX) as a local reader of Cyrillic scans — measurement of 2026-12-15

All pages are invented (persona Dauren Alzhanov), rendered with Arial into image-only PDFs. No API model calls.
A Mac with Apple silicon. Weights: `ibm-granite/granite-docling-v2-500m-mlx`, 1.1 GB on disk.

**What the repository holds (2026-12-15).** The scripts, the reference texts (`pages/*.txt`, `pages/meta.json`), the scores (`runs/scores*.json`), the kept `/usr/bin/time -l` logs (`runs/time/`) and this report. The page images (`pages/*.pdf`, `*.png`, `*.jpg`) and the raw reader outputs (`runs/*.json` other than the scores) are kept outside the repository, beside the model weights; the pages are made again by `scripts/make_pages.py`, `make_pages_kk.py`, `make_pages_part8.py` (seeded) and `make_multi.swift`, and the runs by the readers named below.

## Pages (`pages/*.pdf`, reference text `pages/*.txt`)

| Page | What |
|---|---|
| ru-plain | 11 lines of Russian, 200 dpi |
| ru-table | A 4×7 table with grid, a title and a note, 200 dpi |
| ru-poor | ru-plain rotated 1.2°, low contrast, 150 dpi, blur, noise, JPEG q35 |
| ru-verypoor | ru-plain rotated −2.6°, lower contrast, 100 dpi, blur, noise, JPEG q20 |
| mix | 8 lines of Russian with Latin terms, an e-mail, a version, an issue key |
| kk | 7 lines of Kazakh |
| dense | two columns of 22 px print: Russian, Kazakh, mixed lines |
| blank | an empty page |

## Readers

- `ocr-earlier`: Docling 2.99 standard PDF pipeline with the worker's own options, recognizer `PP-OCRv6_rec_small`, orientation classifier on (before commit 0cec949).
- `ocr-current`: the same with `cyrillic_PP-OCRv5_rec_mobile`, classifier off (now committed).
- `granite-auto`: mlx-vlm 0.8.4 per the model card, 144 dpi render, `<doclang>` prompt, the density router picks the route; DocLang → Markdown with `DocLangDocDeserializer`.
- `granite-fine`: the same with the fine route forced.
- `docling-vlm`: Docling 2.99 `VlmPipeline` with `InlineVlmOptions(MLX, DOCLANG, prompt "<doclang>", scale 2.0)`, plus a measurement-only shim (below).

## Results

CER: edit distance between normalized Markdown and the reference, over the reference length (reading order counts).
Words: reference words found (multiset). Look-alike: words right only after folding Latin look-alike letters to Cyrillic.

| Page | ocr-earlier | ocr-current | granite-auto | granite-fine | docling-vlm |
|---|---|---|---|---|---|
| ru-plain | 91.5 % · 1/91 | 0.0 % · 91/91 | 0.0 % · 91/91 | 0.0 % · 91/91 | 0.0 % · 91/91 |
| ru-table | 65.0 % · 35/66 · cells 19/28 | 1.7 % · 54/66 · cells 22/28 | 0.0 % · 66/66 · cells 28/28 | 0.0 % · 66/66 · cells 28/28 | 0.0 % · 66/66 · cells 28/28 |
| ru-poor | 93.7 % · 1/91 | 0.0 % · 91/91 | 0.0 % · 91/91 | 0.0 % · 91/91 | 0.0 % · 91/91 |
| ru-verypoor | 96.3 % · 1/91 | 2.2 % · 84/91 | 1.2 % · 86/91 | 1.2 % · 86/91 | 1.1 % · 87/91 |
| mix | 88.4 % · 1/67 | 5.9 % · 55/67 · look-alike 6 | 0.5 % · 65/67 · 1 | 0.2 % · 66/67 · 1 | 1.2 % · 64/67 · 1 |
| kk | 96.1 % · 0/41 | 0.3 % · 40/41 | 0.3 % · 40/41 | 0.6 % · 39/41 | 0.6 % · 39/41 |
| dense | 91.5 % · 2/172 | 1.9 % · 165/172 | 2.1 % · 155/172 | 1.5 % · 158/172 | 1.8 % · 156/172 |
| blank | — | — | empty Markdown | — | empty Markdown |

What the errors are:
- ocr-current on the table: digit groups merged (`1200 000`, `150000`), 22/28 cells exact.
- ocr-current on mix: Latin words get Cyrillic look-alike letters (`Кпоwlеdgе`, `daurеn@ехатрlе.com`, `таіn`).
- Granite on mix: the Russian conjunction `а` read as Latin `a` (all three Granite runs); `CI` read as `Cl` (granite-auto and docling-vlm, not granite-fine).
- Granite on dense: Kazakh letters ғ, ң, қ, ө, ү, і lose their marks in small print (`сағат` → `сагат`, `қажет` → `кажет`); and one plausible real-word substitution in Russian, `поставке` → `подрядке` (granite-auto and docling-vlm; granite-fine and ocr-current are right).
- ru-verypoor: both readers misread a few words (`отчёта` → `отчета` in all four; `Решили` → `Решими` in granite-auto and granite-fine; OCR `Даурен` → `Деурен`).
- Blank page: Granite emitted one `furniture` element of quote marks; the Markdown is empty.

## Speed and memory (this Mac)

| | ocr-current | granite (mlx-vlm) | docling-vlm |
|---|---|---|---|
| Seconds per page, warm, this set | 0.58–1.03 | 1.03–2.81 (auto), 0.95–2.66 (fine) | 0.89–2.68 |
| Model load | 0.8 s pipeline init | 1.0 s | 1.2 s init |
| Process wall time, 7 pages | 10.0 s | 15.3 s (auto) | 14.8 s (8 pages) |
| Peak resident (process), decimal GB | 2.31 | 1.94 | 2.01 |
| Peak memory footprint (incl. GPU unified), decimal GB | 2.02 | 3.38 (auto), 3.67 (fine) | 3.45 |
| MLX peak | — | 1751 MiB (auto), 1828 MiB (fine) | — |

The first Granite run on this Mac (5 pages) took 56 s of wall time and 3.7 s on its first page (a cold start, seen in the console; its JSON was overwritten by the later run, so the verifier could not recheck it); later runs as above.

## How it plugs into Docling 2.99

1. Directly through mlx-vlm (the model card's path) works as is: `generate` → DocLang → `DocLangDocDeserializer().deserialize_str(...).export_to_markdown()`.
2. Docling 2.99's own `VlmPipeline` works with `InlineVlmOptions(repo_id=…, prompt="<doclang>", response_format=DOCLANG, inference_framework=MLX, scale=2.0)` and the weights linked under `artifacts_path/ibm-granite--granite-docling-v2-500m-mlx`, but only after two changes:
   - Docling 2.99 imports `docling_core.experimental.doclang.DoclangDeserializer` for DOCLANG; neither docling-core 2.82 (the pinned runtime) nor 2.110 has that module, so the page fails with `ModuleNotFoundError`. A shim mapping it to `docling_core.transforms.deserializer.doclang.DocLangDocDeserializer` fixes it for the measurement.
   - mlx-vlm 0.8.4 requires transformers ≥ 5.14 (the resolver reported the same for every release from 0.8.1); the pinned runtime has transformers 5.8.1, and docling-ibm-models 3.15.0 caps transformers below 5.9 on macOS. The resolver moved to docling-ibm-models 3.13.2, docling-core 2.110.0, transformers 5.24.1. So it is a new pinned runtime, not a package added to the current one.
   - Docling's MLX model does not call the density router; it always runs the coarse route.
3. Not checked: Metal inside the worker's `sandbox-exec` profile; multi-page PDFs; real scans (photos, stamps, handwriting, other fonts).

## Verification

A separate Sonnet verifier recomputed every figure with its own scorer (`verify/`): all CER, word and cell figures within 0.1 point, all error quotes and integration claims confirmed; its corrections (the granite-auto minimum, memory units, which run made which error, the cold start) are applied above.

## Second round: the 2B model and the Kazakh question (2026-12-15)

The owner chose to measure `ibm-granite/granite-docling-v2-2b-mlx` (8-bit, 3.0 GB on disk) before the build. Two invented pages were added (`scripts/make_pages_kk.py`): `kk-small` (11 lines of Kazakh at 22 px) and `ru-kk-mix` (Russian and Kazakh paragraphs in turn). The 2B has no fine route; it ran on the coarse route. ocr-current ran in the pinned Docling runtime. Runs: `runs/all-ocr-current.json`, `runs/all-granite500-{auto,fine}.json`, `runs/granite2b-coarse.json`; scores `runs/scores-2b.json`.

Kazakh words kept: reference words with a Kazakh-specific letter found exactly. Kazakh letters kept: the letters ә ғ қ ң ө ұ ү һ і of the reference found in the output (multiset).

| Page | ocr-current | granite 500M fine | granite 2B coarse |
|---|---|---|---|
| kk | 40/41 words · kk words 27/28 · letters 41/42 | 39/41 · 27/28 · 41/42 | 39/41 · 26/28 · 40/42 |
| dense | 165/172 · 24/26 · 37/39 | 158/172 · 13/26 · 28/39 | 156/172 · 13/26 · 27/39 |
| kk-small | 76/86 · 53/63 · 92/102 | 50/86 · 29/63 · 71/102 | 63/86 · 43/63 · 81/102 |
| ru-kk-mix | 55/56 · 15/16 · 25/26 | 46/56 · 7/16 · 17/26 | 52/56 · 13/16 · 23/26 |

On the Russian pages the 2B equals the 500M (ru-plain, ru-poor 91/91, table 28/28, mix 66/67) except ru-verypoor, where it is worse (79/91 against 86/91). The blank page gives empty Markdown.

Speed and memory of the 2B on this Mac (two runs of the 10 pages): 2.25–5.54 s per page with text (blank 1.26 s; 1.96–2.85 times the 500M fine route per page, 2.19 overall), 37.3 s wall for the 10 pages (the second run; the first run's figures were not kept), peak resident 3.64 GB (3475 MiB), peak footprint 5.58 GB decimal, MLX peak 3444 MiB, load 1.2 s.

So the 2B does not reach the OCR on Kazakh small print either: on `kk-small` it keeps 43 of 63 Kazakh words against the OCR's 53, and on `dense` 13 of 26 against 24. The choice it leaves is the 500M for Russian and English pages, and Kazakh pages stay on the OCR.

A separate Sonnet verifier recomputed this section (`verify2/`): every table cell and rule figure confirmed; its wording corrections are applied.

### A rule that names a page Kazakh before Granite reads it

From the page's OCR text, which the route has already: count the Cyrillic words that hold a Kazakh-only letter, without і (the OCR writes Cyrillic і for a Latin i, as in `АPІ` and `таіn`, and і is also Ukrainian and Belarusian): ә ғ қ ң ө ұ ү һ in either case.

| Page | Kazakh-only letters, % of Cyrillic letters | Words with them, % of Cyrillic words |
|---|---|---|
| ru-plain, ru-table, ru-poor, ru-verypoor, mix | 0 | 0 |
| kk | 8.13 % | 19 words, 46.3 % |
| dense | 1.96 % | 16 words, 10.1 % |
| kk-small | 8.05 % | 43 words, 50.0 % |
| ru-kk-mix | 3.40 % | 12 words, 21.4 % |

With all-Russian pages at 0 and Kazakh or mixed pages at 10.1 % or more (dense is the tightest, 10.06 %), a bar of at least 3 such words and at least 5 % of the page's Cyrillic words separates every page here; a mixed page then stays on the OCR, which reads it best (55/56). Three words keep a Russian page that names a Kazakh person (`Әлжанов`) on Granite. These are invented pages in one font; the bar is to be measured again on the build's realistic pages.


## Part 8 measurement (SPEC-115), 2026-12-15

Run exactly as part 8 of SPEC-115 defines it; nothing was judged or changed in the design. A Mac with Apple silicon. No install, no download, no network, no model API. All pages are invented (persona Dauren Alzhanov); a search of the pages, runs and scripts for the forbidden real names and addresses finds nothing.

### Environments

| | Granite reader | ocr-current reader |
|---|---|---|
| Interpreter | Python 3.12.13 (the measurement environment of the first rounds) | Python 3.12.13 (the pinned Docling runtime) |
| Packages | mlx 0.32.5, mlx-vlm 0.8.4, transformers 5.24.1, docling-core 2.110.0, pillow 12.3.0 | docling 2.99.0, docling-core 2.82.0, docling-ibm-models 3.15.0, transformers 5.8.1, rapidocr 3.10.0, onnxruntime 1.31.1 |
| Model | `ibm-granite/granite-docling-v2-500m-mlx` (bf16), 144 dpi render for a PDF page, a picture at its own pixels, `<doclang>` prompt, temperature 0, at most 4096 tokens, `stream_generate` (per-token log-probabilities), no draft model | the worker's own `pdf_options` (variant `current`: `cyrillic_PP-OCRv5_rec_mobile`, orientation classifier off); pictures through Docling's image pipeline with the same options, as `docling_image_trial` builds it |

Scripts (all take their paths as arguments or environment variables): `scripts/make_pages_part8.py` and `scripts/make_multi.swift` (pages), `scripts/admission.py` (the admission rule of part 3 step 1), `scripts/granite_reader2.py`, `scripts/ocr_reader2.py`, `scripts/run_part8.sh` (the runs), `scripts/score_part8.py` and `scripts/tables_part8.py` (scores and tables). Runs: `runs/granite-fine-{1,2}.json`, `runs/granite-auto-{1,2}.json`, `runs/ocr-current-{1,2}.json`; scores `runs/scores-part8.json`; a memory diagnostic `runs/diag-nophoto.json`. Pages and reference texts: `pages/`, with `pages/meta.json` (which reference lines are Kazakh, the reference tables, the pages expected to be Kazakh-bearing).

### New pages

| Page | What was made |
|---|---|
| photo (`photo.jpg`), photo-pdf | A printed Russian letter, camera model with yaw 10 deg and pitch 4 deg (a perspective warp of 10 deg), light falling off by 40 % from the left edge to the right, Gaussian blur 1.3 px, noise, JPEG quality 55 (1654 x 2339 px). The PDF is the same image alone on a page |
| stamp | A Russian letter, a round blue stamp (rotated 12 deg, three printed lines) and a blue signature scribble, both over the same three text lines; the stamp's printed words are in the reference |
| serif, mono, narrow | One Russian text at 9 pt (25 px at 200 dpi) in Times New Roman, Courier New and Arial Narrow, with bold, italic and bold italic words |
| multi | Six pages, a real PDF: page 1 native text (a text layer, written by CoreText through `make_multi.swift`; pypdfium2 reads 400 characters from it); page 2 native text plus a picture holding four printed lines (the picture covers 8.6 % of the page); pages 3, 4, 5 scans (page 4 with a 4 x 7 table); page 6 a blank scan (noise, rotation, JPEG). The admission rule of part 3 step 1, applied by `admission.py` (no native text and one bitmap over 70 %): pages 3 to 6 are full-page scans, pages 1 and 2 are not (page 1: 400 native characters, no bitmap; page 2: 111 native characters, bitmap 8.6 %) |
| ru-kk-lines | 312 Russian words and two Kazakh lines (9 Kazakh-only-letter words by the reference) |
| ru-kk-names | A Russian page with two Kazakh-spelled names, once each (`Әлжанов`, `Қарағанды`), 102 Cyrillic words |
| kk-ru-mixed | A Kazakh page with Russian terms (`ООО`, `НДС`, `счёт-фактура`, `накладная`, `акт сверки`, `прайс-лист`) and numbers |
| no-text | A picture of shapes and gradients (PNG, 1200 x 1600) |

`kk-small` and `ru-kk-mix` (made earlier) and the eight pages of the first measurement are the rest of the set: 21 pages with text, plus `blank`, `no-text` and the blank scan `multi-p6`. Granite read every page of the set except `multi-p1` and `multi-p2` (not admitted: native text); `ocr-current` read all of them. In the first pass `ru-kk-names` was drawn with lines running off the right edge (the clipped words showed up as `тр` for `три`); the page was drawn again with narrower lines and **every run was redone**, and only the second pass is reported. The pages redrawn were `ru-kk-names` and the scans of pages 3 and 5 of `multi` (their lines also ran to the edge).

### Results per page

Cell: CER · reference words found (multiset, whole page) · exact table cells · look-alike words · Kazakh words kept (reference Kazakh lines). Score definitions are those of the first measurement (`scripts/score.py`); `granite-*` is scored on the items the route would keep (text items and tables; picture elements and furniture dropped), the Markdown export also holds `<!-- image -->` and a picture's annotation (`Icon` four times on `no-text`, `Stamp` on `stamp`).

| Page | ocr-current | granite-fine | granite-auto | fine outcome · tokens |
|---|---|---|---|---|
| ru-plain | 0.0 % · 91/91 | 0.0 % · 91/91 | 0.0 % · 91/91 | read · 396 |
| ru-table | 1.7 % · 54/66 · cells 22/28 | 0.0 % · 66/66 · cells 28/28 | 0.0 % · 66/66 · cells 28/28 | read · 227 |
| ru-poor | 0.0 % · 91/91 | 0.0 % · 91/91 | 0.0 % · 91/91 | read · 396 |
| ru-verypoor | 2.2 % · 84/91 | 1.2 % · 86/91 | 1.2 % · 86/91 | read · 395 |
| mix | 5.9 % · 55/67 · look-alike 6 | 0.2 % · 66/67 · look-alike 1 | 0.5 % · 65/67 · look-alike 1 | read · 218 |
| kk | 0.3 % · 40/41 · kk words 27/28 | 0.6 % · 39/41 · kk words 27/28 | 0.3 % · 40/41 · kk words 27/28 | read · 300 |
| dense | 1.9 % · 165/172 · look-alike 3 · kk words 24/26 | 1.5 % · 158/172 · look-alike 1 · kk words 13/26 | 2.1 % · 155/172 · look-alike 1 · kk words 11/26 | read · 792 |
| kk-small | 1.4 % · 76/86 · kk words 53/63 | 6.9 % · 50/86 · kk words 29/63 | 8.9 % · 42/86 · kk words 21/63 | read · 595 |
| ru-kk-mix | 0.2 % · 55/56 · kk words 15/16 | 2.1 % · 46/56 · kk words 7/16 | 1.5 % · 49/56 · kk words 9/16 | read · 325 |
| photo | 0.0 % · 96/96 | 0.0 % · 96/96 | 0.0 % · 96/96 | read · 373 |
| photo-pdf | 0.0 % · 96/96 | 0.0 % · 96/96 | 0.0 % · 96/96 | read · 373 |
| stamp | 16.1 % · 72/87 | 5.6 % · 82/87 | 5.6 % · 82/87 | read · 345 |
| serif | 0.8 % · 150/151 | 0.1 % · 150/151 | 0.8 % · 146/151 | read · 517 |
| mono | 0.7 % · 150/151 | 0.4 % · 149/151 | 0.5 % · 149/151 | read · 517 |
| narrow | 1.1 % · 150/151 | 0.0 % · 151/151 | 0.1 % · 150/151 | read · 516 |
| multi-p3 | 0.0 % · 51/51 | 0.0 % · 51/51 | 0.0 % · 51/51 | read · 225 |
| multi-p4 | 1.4 % · 46/53 · cells 25/28 | 0.0 % · 53/53 · cells 28/28 | 0.0 % · 53/53 · cells 28/28 | read · 188 |
| multi-p5 | 0.0 % · 56/56 | 0.0 % · 56/56 | 0.2 % · 55/56 | read · 231 |
| ru-kk-lines | 0.0 % · 324/324 | 0.5 % · 317/324 | 0.9 % · 312/324 | read · 1175 |
| ru-kk-names | 0.0 % · 104/104 | 0.1 % · 103/104 | 0.1 % · 103/104 | read · 378 |
| kk-ru-mixed | 0.3 % · 86/87 | 2.2 % · 77/87 | 2.6 % · 75/87 | read · 488 |

Word recall on the Russian lines of the reference only (a page's Kazakh lines left out), the figure behind B1:

| Page | ocr-current Russian-line recall | granite-fine |
|---|---|---|
| ru-plain | 100.0 % | 100.0 % |
| ru-table | 81.82 % | 100.0 % |
| ru-poor | 100.0 % | 100.0 % |
| ru-verypoor | 92.31 % | 94.51 % |
| mix | 82.09 % | 98.51 % |
| dense | 96.3 % | 99.26 % |
| ru-kk-mix | 100.0 % | 100.0 % |
| photo | 100.0 % | 100.0 % |
| photo-pdf | 100.0 % | 100.0 % |
| stamp | 82.76 % | 94.25 % |
| serif | 99.34 % | 99.34 % |
| mono | 99.34 % | 98.68 % |
| narrow | 99.34 % | 100.0 % |
| multi-p3 | 100.0 % | 100.0 % |
| multi-p4 | 86.79 % | 100.0 % |
| multi-p5 | 100.0 % | 100.0 % |
| ru-kk-lines | 100.0 % | 99.68 % |
| ru-kk-names | 100.0 % | 99.04 % |

Looking at the table: `granite-auto` chose the coarse route on all 24 pages it read (the router flag was false every time), as on the earlier seven; its recall is lower than `fine` on the realistic pages (2053/2168 against 2074/2168 over all text).

### Guard (part 5)

Per-word minimum token probability; a word under the threshold is uncertain, and so is a Granite word inside a replaced span of at most 3 words against that page's `ocr-current` text, skeleton-folded (look-alike letters, `ё` to `е`, spans equal once joined left out; only replaced spans, as the text says). A wrong word is a Granite word (`[^\W_]+`, NFC, case-folded, `ё` to `е`) not in the page's reference word set.

Guard per page (granite-fine, threshold 0.8):

| Page | words | wrong | wrong listed (prob / OCR / either) | right listed |
|---|---|---|---|---|
| ru-plain | 91 | 0 | 0 / 0 / 0 | 0 |
| ru-table | 66 | 0 | 0 / 0 / 0 | 0 |
| ru-poor | 91 | 0 | 0 / 0 / 0 | 0 |
| ru-verypoor | 91 | 2 | 2 / 2 / 2 | 10 |
| mix | 72 | 1 | 0 / 0 / 0 | 4 |
| kk | 41 | 2 | 2 / 2 / 2 | 6 |
| dense | 174 | 14 | 7 / 11 / 12 | 4 |
| kk-small | 86 | 36 | 21 / 34 / 35 | 15 |
| ru-kk-mix | 56 | 10 | 7 / 5 / 8 | 3 |
| photo | 96 | 0 | 0 / 0 / 0 | 0 |
| photo-pdf | 96 | 0 | 0 / 0 / 0 | 1 |
| stamp | 83 | 0 | 0 / 0 / 0 | 3 |
| serif | 153 | 1 | 1 / 1 / 1 | 3 |
| mono | 153 | 2 | 1 / 2 / 2 | 4 |
| narrow | 153 | 0 | 0 / 0 / 0 | 5 |
| multi-p3 | 51 | 0 | 0 / 0 / 0 | 1 |
| multi-p4 | 54 | 0 | 0 / 0 / 0 | 0 |
| multi-p5 | 56 | 0 | 0 / 0 / 0 | 3 |
| ru-kk-lines | 325 | 7 | 4 / 7 / 7 | 6 |
| ru-kk-names | 104 | 1 | 0 / 1 / 1 | 2 |
| kk-ru-mixed | 91 | 10 | 8 / 9 / 10 | 1 |

Totals, granite-fine, threshold 0.8, whole set: 2183 words, 86 wrong, 80 of them listed (93.0 %: 53 by probability, 74 by the OCR cross-check); 71 right words listed (3.25 % of the words). On the 15 pages the Kazakh rule would send to Granite: 1410 words, 7 wrong, 6 listed (85.7 %), 36 right words listed (2.55 %). For `granite-auto` the whole-set figures are 85.0 % and 3.44 %.

The six wrong words that neither mark lists: `a` for `а` on `mix` (probability 1.00) and on `dense` (0.94), `сагат` on `dense` (1.00; the OCR wrote it too), `пайызга` on `kk-small` (1.00), `оку` on `ru-kk-mix` (0.83) and `тексероуден` on `ru-kk-mix` (0.83). Of the 15 routed pages only `mix` (the look-alike `a`) has an unlisted wrong word that is not on a Kazakh-bearing page.

### Kazakh rule (part 3 step 2, B10)

Kazakh rule on ocr-current text:

| Page | Kazakh words | Cyrillic words | share | classed Kazakh-bearing | expected |
|---|---|---|---|---|---|
| blank | 0 | 0 | 0.0 % | False | False |
| dense | 16 | 159 | 10.06 % | True | True |
| kk | 19 | 41 | 46.34 % | True | True |
| kk-ru-mixed | 27 | 77 | 35.06 % | True | True |
| kk-small | 43 | 86 | 50.0 % | True | True |
| mix | 0 | 55 | 0.0 % | False | False |
| mono | 0 | 147 | 0.0 % | False | False |
| multi-p1 | 0 | 55 | 0.0 % | False | False |
| multi-p2 | 0 | 34 | 0.0 % | False | False |
| multi-p3 | 0 | 49 | 0.0 % | False | False |
| multi-p4 | 0 | 29 | 0.0 % | False | False |
| multi-p5 | 0 | 54 | 0.0 % | False | False |
| multi-p6 | 0 | 0 | 0.0 % | False | False |
| narrow | 0 | 148 | 0.0 % | False | False |
| no-text | 0 | 0 | 0.0 % | False | False |
| photo | 0 | 94 | 0.0 % | False | False |
| photo-pdf | 0 | 94 | 0.0 % | False | False |
| ru-kk-lines | 9 | 325 | 2.77 % | True | True |
| ru-kk-mix | 12 | 56 | 21.43 % | True | True |
| ru-kk-names | 2 | 102 | 1.96 % | False | False |
| ru-plain | 0 | 83 | 0.0 % | False | False |
| ru-poor | 0 | 83 | 0.0 % | False | False |
| ru-table | 0 | 30 | 0.0 % | False | False |
| ru-verypoor | 0 | 83 | 0.0 % | False | False |
| serif | 0 | 147 | 0.0 % | False | False |
| stamp | 0 | 74 | 0.0 % | False | False |

`ru-kk-lines` is at 2.77 % (9 words), `ru-kk-names` at 1.96 % with 2 words: both the share (1.96 % is under 2 %) and the three-word floor keep it on Granite; the share alone is a close call (two words in 102). There is no English page in the set (the list of part 8 has none).

### Time and memory

Timing and memory:

| Run | load s | median s/page | max s (page) | max tokens (page) | MLX peak MiB | peak footprint GB | wall s |
|---|---|---|---|---|---|---|---|
| fine-1 | 1.17 | 2.3 | 7.301 (ru-kk-lines) | 1175 (ru-kk-lines) | 2463 | 4.96 | 66.75 |
| fine-2 | 1.08 | 2.2 | 6.456 (ru-kk-lines) | 1175 (ru-kk-lines) | 2463 | 4.96 | 65.34 |
| auto-1 | 1.07 | 2.56 | 8.811 (ru-kk-lines) | 1174 (ru-kk-lines) | 2462 | 4.86 | 75.53 |
| auto-2 | 1.01 | 2.0 | 8.264 (ru-kk-lines) | 1174 (ru-kk-lines) | 2462 | 4.86 | 63.23 |
| ocr-current-1 | init 0.82 | 0.8 | 1.48 | — | — | 3.18 | 26.61 |
| ocr-current-2 | init 0.81 | 0.76 | 1.3 | — | — | 3.22 | 25.76 |

Per page (granite-fine, seconds, run 2): the minimum over pages with text 1.17, the median 2.2, the maximum 6.46 (`ru-kk-lines`, 1175 tokens); `photo` (the full-size picture) 3.6 to 3.8 s. The two runs were made on a Mac that other work shared; the first full pass of the earlier page set (before `ru-kk-names` was redrawn) read at a median of 1.5 to 1.8 s, so the spread between passes is about 0.7 s. A "run" is one process: model load, one warm-up read of `ru-plain` (not recorded), then the set; the seconds include the render, the router (auto) and the work of getting every token's probability. The MLX peak is 1828 MiB (fine) and 1751 MiB (auto) on every page except `photo` (2463 MiB; the picture is 1654 x 2339 px, 3.87 megapixels, against 1191 x 1684 for a 144 dpi render of a page) and `no-text` (1909 MiB fine, 1895 auto). Diagnostic (`runs/diag-nophoto.json`, fine route, the same pages without `photo.jpg` and with a copy of the photo scaled to 1191 x 1684): MLX peak 1909 MiB, **peak memory footprint 4.06 GB**, peak resident 2.07 GB; the scaled photo reads 96/96 words in 1.85 s. The `ocr-current` run: 0.76 to 0.80 s median per page (the file's time shared over its pages), pipeline init 0.8 s, footprint 3.2 GB.

### Substitutions (B4)

Substitutions (granite-fine):
- dense: `құктапар` for `құжаттар` (distance 4, probability 0.3679, listed: True)
- kk-small: `төйт` for `өтті` (distance 3, probability 0.5698, listed: True)
- kk-small: `Ғыймнын` for `Ұйымның` (distance 4, probability 0.6456, listed: True)
- ru-kk-lines: `қужтатар` for `құжаттар` (distance 3, probability 0.6873, listed: True)
- kk-ru-mixed: `қужтартды` for `құжаттарды` (distance 4, probability 0.5353, listed: True)

Substitutions (ocr-current):
- stamp: `ФОНД` for `ноябрь` (distance 5)
- stamp: `СЕВЁР` for `внесена` (distance 5)
- stamp: `ДОКУМЕНТОВ` for `задолженности` (distance 9)


All five of Granite's are garbled Kazakh words on Kazakh-bearing pages (never sent to Granite under part 3 step 2) and all five are on the uncertain list (probabilities 0.37 to 0.69, all flagged by both marks). On the 15 pages the route would send, Granite has none. The three `ocr-current` entries are reading-order artifacts of the stamp's words (the stamp text is read at another place in the sequence), not wrong words; they are counted by the same mechanical rule. The earlier `подрядке` for `поставке` does not occur on the fine route (it did not before either); on the coarse route (`granite-auto`) it occurs again on `dense` (probability 0.50), and `granite-auto` has 12 substitutions in the set, among them real Russian words garbled on `serif` (`коилюю` for `копию`), `mono` (`семьледеят`) and `ru-kk-lines` (`юстриом` for `юристом`, `перечислено` for `перечислю`).

### Bars (reader: granite-fine, the route rule of part 3)

| Bar | Result | Figures |
|---|---|---|
| B1 Russian | **PASS** | Word recall on the Russian lines of all Russian text: Granite 1867/1884 = 99.10 %, `ocr-current` 1823/1884 = 96.76 % (Granite 2.34 points higher); lowest Russian page: `stamp` 94.25 % (≥ 90 %) |
| B2 Tables | **PASS** | Exact cells 56/56 = 100 % (`ru-table` 28/28, `multi-p4` 28/28); `ocr-current` 47/56 = 83.9 % (22/28 and 25/28) |
| B3 Look-alikes | **PASS** | Granite 2 (`mix` 1, `dense` 1); `ocr-current` 9 (`mix` 6, `dense` 3). 2 ≤ 9 and 2 ≤ 2 |
| B4 Substitutions | **FAIL** as written (whole set); pass on the pages the route sends | 5 in the set (limit 2), all five in their page's uncertain list, all five on Kazakh-bearing pages (`dense`, `kk-small` twice, `ru-kk-lines`, `kk-ru-mixed`); 0 on the 15 pages the Kazakh rule leaves to Granite |
| B5 Kazakh | **FAIL** (as expected; decides nothing by itself, part 9) | Kazakh word recall 76/133 = 57.1 % against `ocr-current` 119/133 = 89.5 % (not within 2 points; `ocr-current` itself is also under 95 %); Kazakh-specific letters kept 157/209 = 75.1 % (70/120 = 58.3 % without `і`) against 195/209 = 93.3 %. Per page words kept, Granite / OCR: `kk` 27/28, 27/28; `kk-small` 29/63, 53/63; `dense` 13/26, 24/26; `ru-kk-mix` 7/16, 15/16 |
| B6 Guard | **PASS** | 80 of 86 wrong words listed (93.0 %); 71 right words listed = 3.25 % of 2183 words. Routed pages only: 6 of 7 (85.7 %), 2.55 % |
| B7 Photographed page | **PASS** | `photo` (JPEG) 96/96 = 100 % and `photo-pdf` 96/96 = 100 %; `ocr-current` 100 % on both |
| B8 Controls | **PASS** | `blank`: `invalid` on fine (129 tokens, the "mismatched tag" error), `empty` on auto (32 tokens); `no-text`: `empty` on both (35 and 18 tokens); no word kept by the route on either (the fine Markdown export holds four picture annotations `Icon`, which the route drops). See the finding below on `multi-p6` |
| B9 Time and memory | **FAIL** on the footprint only | Median 2.2 and 2.3 s per page (limit 4), maximum 6.46 and 7.30 s (limit 10), load 1.1 and 1.2 s (limit 3), most tokens on a page 1175 of the 2048 allowed (`ru-kk-lines`): all pass. Peak memory footprint **4.96 GB** in both runs (limit 4.5): fails; it is the full-size `photo.jpg` (MLX peak 2463 MiB against 1828 on every page-sized input); without it, 4.06 GB (diagnostic run) |
| B10 Kazakh rule | **PASS** | No Russian page is classed Kazakh-bearing (`ru-kk-names` 2 words, 1.96 %; `mix`, `photo`, `stamp` and the rest 0); all six expected pages are (`kk` 19 words 46.3 %, `kk-small` 43 / 50.0 %, `dense` 16 / 10.06 %, `ru-kk-mix` 12 / 21.4 %, `ru-kk-lines` 9 / 2.77 %, `kk-ru-mixed` 27 / 35.1 %) |

Reading the "After the measurement" rule of part 8 literally (B1 to B4 or B6 to B10 failing means nothing is built), B4 and B9 fail. The two failures have narrow causes, shown above: B4's five substitutions are all on Kazakh-bearing pages that part 3 step 2 keeps on the OCR, and B9's footprint is caused by one page-sized picture at 3.87 megapixels. This is a statement of the figures, not a judgement of the design.

### Finding outside the listed bars

`multi-p6`, the blank scan of the `multi` file (paper grey, noise, JPEG; the OCR finds no text, so the route would send it), read on the fine route with outcome `read`: one text element over the whole page, `<rtl>الدخل 2021/2022</rtl>` (Arabic, a year), 21 tokens, three words with probabilities 0.02, 0.04 and 0.43 (all under 0.80, so all uncertain). The clean `blank` page (B8's control) does not do this. On the auto (coarse) route the same page gives outcome `empty` (a `picture`). The cross-check cannot list the words, since the OCR has no words to compare (only replaced spans are listed). So on `fine`, an empty scanned page with scan noise can add three hallucinated words to a note, marked uncertain by the probability.

### Constants (set by their rules)

| Constant | Value | By |
|---|---|---|
| `GRANITE_ROUTE` | `fine` | Over the set `auto` has 0.97 point **less** word recall than `fine` (2053/2168 against 2074/2168; on Russian text 1856 against 1867 of 1884, 0.58 less), and 12 substitutions against 5: the rule asks for at least 0.5 point more with no more substitutions |
| `GRANITE_THRESHOLD` | `0.8` | Right words flagged by probability alone, % of the words, at 0.6 / 0.7 / 0.8: 0.50 / 1.74 / 2.34 (whole set), 0.21 / 1.06 / 1.63 (routed pages only); the largest value at or under 3 % is 0.8 in both readings |
| `KK_MIN_WORDS`, `KK_MIN_SHARE` | `3`, `2 %` | B10 passes, so they stay |
| `GRANITE_MODEL`, `GRANITE_KAZAKH` | not set here (part 9) | B5 fails again on the realistic pages (57.1 % of Kazakh words kept), so part 9's third line stands: `500m`, `false` |

### Where the procedure was ambiguous, and what was chosen

1. **"The set" for B4, B6, B3, B1 and the choice of route.** The text says "in the set". It was read as every page of the set that Granite read (Kazakh-bearing pages included), because the spec names no exclusion; the figures on the 15 pages the Kazakh rule would send are given beside them (B4: 0 substitutions; B6: 85.7 % and 2.55 %; the threshold: the same 0.8). B4's verdict depends on this choice.
2. **"Russian text" (B1)** is the reference lines that are not Kazakh (line tags in `pages/meta.json`), on every page that holds some; the Kazakh lines of `dense`, `ru-kk-mix`, `ru-kk-lines` are left out, and a Kazakh-spelled name inside a Russian line (`ru-kk-names`) counts as Russian text. Pages not read by Granite (`multi-p1`, `multi-p2`) are out.
3. **Wrong word (B6):** a Granite word not in the page's reference word set (not a multiset), as in the earlier probes; a look-alike Latin `a` for `а` is wrong. **Substitution (B4):** the hypothesis words are aligned to the reference words by a sequence matcher on skeletons (look-alikes folded), words in a replaced block are paired by minimum edit distance (blocks over 30 words on a side are not paired), and a paired wrong word of at least 4 letters (letters, not digits) at distance 3 or more on the skeletons counts. A lost Kazakh mark or a look-alike is therefore not a substitution; a merged or dropped word can be (it was, in the first pass, on the clipped page).
4. **Words of the guard** come from the DocLang text with its tags removed (every text in the reading, furniture included), not from the Markdown; the recall scores use the route's items. The two word lists have the same length on every page of the run.
5. **B5 letters:** the earlier definition (`ә ғ қ ң ө ұ ү һ і`) is used for the verdict; the figure without `і` is given beside it. Both fail.
6. **B8** is judged on the words the route keeps (picture elements are dropped by part 3 step 6); the raw Markdown export holds `Icon` four times on `no-text` (fine route).
7. **B9:** "per page" is every Granite read of the set (24 reads, including the blank pages and `no-text`); "warm" is a read after one warm-up read in the same process; the peak footprint is the process figure `/usr/bin/time -l` prints, which includes the model, the interpreter and the images. A picture is read at its own pixels (the spec's "normalized frame PNG" of the image route has no size rule to copy); a PDF page at 144 dpi. The time logs themselves are not kept in the tree (they hold install paths); their figures are in `runs/scores-part8.json`.
8. **The cross-check** lists only replaced spans (insertions and deletions are not listed), as the text of part 5 says; this is why the hallucinated words of `multi-p6` cannot be listed by it.
9. **`multi` in the OCR reader:** the six-page file is converted whole and each page's Markdown is taken with `page_no`; the seconds per page are the file's time divided by six. The native-text pages are read by Docling's own text layer, and are not Granite's.
10. **No English page** is in the set, so B10's "no English page" is vacuous.
11. **Auto's router** was run on the same render as the reading; its flag is in each run file (`fine`).
12. The first pass of the runs (before the three clipped pages were redrawn) was discarded and is not reported.

### Verification of part 8 (2026-12-15)

A separate Sonnet verifier recomputed every bar, the constants, the Kazakh rule per page, the guard and the multi-p6 finding with its own scorer: all confirmed. One figure could not be rechecked because its raw `/usr/bin/time -l` logs were not kept: the B9 peak footprint. The orchestrator ran the fine route again over the same 24 pages and kept the logs in `runs/time/`: peak footprint 4,954,901,144 B (4.95 GB) with `photo.jpg`, 4,061,383,272 B (4.06 GB) without it, which confirms the stored 4.96 GB and the 4.06 GB diagnostic. The verifier's one prose correction (the B10 paragraph on `ru-kk-names`) is applied.


### The photo at the raised limit (2026-12-15)

After `GRANITE_MAX_PIXELS` was raised to 2,100,000 (SPEC-115, the check of Amendment 1's corrections, A17), the orchestrator ran the fine route once more over the same 24 inputs with the photo scaled, as the size loop scales it, to 1219 × 1722 (Lanczos), keeping the `/usr/bin/time -l` log in `runs/time/granite-fine-photo1219.time`: the photo read 96/96 words in 1.47 s with an MLX peak of 1828 MiB (as an A4 page), and the run's peak memory footprint was 4,065,282,664 B (4.07 GB), under B9's 4.5 GB. The raw run is kept with the other raw runs outside the repository.
