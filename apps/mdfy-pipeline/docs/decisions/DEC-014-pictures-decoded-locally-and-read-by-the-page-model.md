---
id: DEC-014
title: Pictures are decoded locally by one library and read by the page model with its two existing prompts
status: accepted
date: 2026-11-23
decided_by: architect
---

## Context

Standalone images and scans are the first format of the owner's order ([Q-013](../archive/OWNER.md)). [SPEC-014](../specs/SPEC-014-standalone-pictures-and-scans.md) specifies them. Its picture input is shared with the DOCX and PPTX specifications. Code will live with five choices: the decoder, where it runs, how text in a picture is recognized, how the page model is asked, and how the eligible text is bound to the source version.

The owner's standing preferences set the criteria. He wants one general mechanism, ready-made libraries where they fit, and local processing where possible. Development runs on cloud models, with small local models only where they are needed. Untrusted input must refuse with stable reasons.

The measurements below were made on 2026-11-23 in a scratch environment outside the repository, with Python 3.14.4 on macOS arm64 and invented pictures only. Two outside facts were checked:
- Pillow 13.0.0 and pillow-heif 1.8.1 install as `cp314-cp314-macosx_11_0_arm64` wheels, about 12 MB each. Pillow 13 decodes AVIF natively.
- pillow-heif's `LICENSES_bundled.txt` states that its binary wheels are GPLv2: they bundle libheif and libde265 (LGPLv3) and the x265 encoder (GPLv2).

## Options

**Decoder.**
1. **Pillow with the pillow-heif plugin (chosen; for HEIC by the owner's answer to [Q-020](../archive/OWNER.md): "pillow-heif").** One library decodes PNG, JPEG, TIFF (multi-page; Group 4 and LZW measured), WebP, GIF, BMP, AVIF and HEIC from memory. It gives EXIF and orientation, a decompression-bomb guard, and a way to limit decoding to named formats, which keeps EPS's Ghostscript call out of reach. It is cross-platform. Measured:
   - output is identical across processes for the same bytes;
   - a 20,000 × 20,000 PNG bomb is refused at open;
   - a truncated JPEG fails at decode;
   - random, ZIP, MP4, MOV, EPS and SVG bytes and a truncated HEIC are not identified.

   Cost: two pinned dependencies. The HEIC wheel is GPLv2.
2. **macOS ImageIO through pyobjc, or `sips`.** System codecs and an MIT binding. It decoded an invented HEIC in memory in 1.0 s with its EXIF. But it is macOS only, a second decoding path beside any other library, and its behaviour on huge or broken files is harder to bound. `sips` also writes an output file. It lost as the general decoder. It stays the recorded fallback for HEIC if a licence that conflicts with GPLv2 is ever named for Knowledge OS (Q-020).
3. **A library per format** (tifffile, imageio and others). More dependencies for the same coverage. It lost.

**Where decoding runs.**
1. **In a child process per inspection or normalization (chosen).** It is started with `sys.executable -I` and an empty environment, with the bytes on stdin, its stderr captured and discarded, warnings counted, and limits of 30 s and 60 s. It follows the pattern of the model transport. Measured on invented corrupt files: libtiff writes its own text to file descriptor 2 on a corrupt LZW TIFF, a corrupt AVIF raises `KeyError`, and Pillow warns on stderr between 89,478,485 and 178,956,970 px. In the service those would reach the log the host filters, or escape the expected exception classes. Child start-up with Pillow measured 0.06 s; at most 17 children run per conversion. Normalizing an 80 Mpx RGBA PNG measured 1.1 s with a 1,297 MB child peak.
2. **In the service process, with warnings captured.** Cheaper, but C libraries can still write to file descriptor 2 or crash the service, and redirecting file descriptor 2 in a threaded service would hide its own log. It lost.

**Text recognition.**
1. **The page model reads the picture, as it reads PDF scans (chosen).** It reuses the role, prompts, schema, validation, budgets and egress rules already accepted for PDF, and follows the policy of developing on cloud models. It can also describe pictures without text, which recognition alone cannot. Invented rendered scenes and graphics test this (SPEC-014 AC-5); real photographs are measured only on material the owner consents to. Cost: cloud requests, and the owner's consent for private material.
2. **Apple Vision OCR through pyobjc**, as in the donor engine. It is local and free, and read an invented clean English page exactly, 60 of 60 lines, the same in two runs, in 0.5 s. The donor's own measurement found no Kazakh and failures on tables and noisy scans; that is evidence about the donor only. It is macOS only, gives no description, and its output can change with the OS, so it could only be a saved reading. It lost for now. It is the candidate for one later local reading route shared by PDF scans and pictures.
3. **A pip OCR engine** (RapidOCR on ONNX Runtime, EasyOCR on torch, PaddleOCR). These are heavy runtimes and downloaded weights, and Kazakh and Cyrillic coverage was not measured. It lost.
4. **None.** A scan would yield nothing. It lost.

**How the page model is asked.**
1. **Two requests per picture with the two existing prompts (chosen):** a transcription, then a description of the visual content, with the transcription passed as native text so it is not repeated. No new prompt; SPEC-013 moves these two verbatim into the shared service. Cost: two requests per picture, so a 16-request budget reads at most 16 transcriptions per file.
2. **The transcription prompt alone**, as for PDF scans. Half the requests, but a photo without text yields nothing. It lost.
3. **A new combined prompt.** One request, but a third prompt with its own tuning and evidence, outside SPEC-013's shared service. It lost for this release.

**The temporary adapter.** `page_reader` labels every picture `image/png`.
1. **Send PNG only until SPEC-013 slice 4, importing the PDF reading code without editing it (chosen).** No prompt or egress logic is copied. Measured cost: a 12 MP photo-like picture goes out at 2,048 × 1,536 within 4 MiB, but a worst-case noise picture is reduced to 1,257 × 943.
2. **A copy of the reader in the new module that can send JPEG**, with prompt digests pinned equal by a test. Full resolution for photos, but a second copy of the egress and budget rules for one release. It lost: duplicated egress logic is the larger risk.

**Binding.** `rederive` (chosen): the native layer — format, units, dimensions, capture date — is deterministic and is re-read from headers without decoding pixels, and the saved readings are re-placed. `stored_reading` lost: DEC-013 keeps it for local readings that cannot be repeated, and it checks less.

## Decision

- Pictures are decoded locally by Pillow, with pillow-heif for HEIC (Q-020). Decoding is restricted to the accepted formats and runs in a child process. Pixels are decoded only for a picture about to be sent.
- Text and visual content are read by the existing page role, with two requests per picture and the two existing prompts.
- The adapter sends PNG only until SPEC-013 slice 4 and imports the PDF reading code unchanged.
- The format binds by `rederive`. The page model's readings stay ineligible for the text role, as for PDF scans.
- Local recognition is not built now.

## Consequences

- A new format with embedded pictures normalizes them through `visual_input.py` and reads them through one session per conversion.
- The cloud page model is the only way an image note gets text. Without it, an image note carries metadata and named unread units.
- Large noisy photos are sent at reduced resolution until slice 4.
- A picture costs two page-model requests.
- A later local reading route has to be added as a reading kind for PDF scans and pictures together, not as image-only code.
- If a licence that conflicts with GPLv2 is ever named for Knowledge OS, only the HEIC decoder changes, to the macOS one (Q-020).
- Each conversion starts up to 17 short child processes; a C decoder's crash or stray output cannot reach the service.

## Amendment after real files (2026-11-23)

The first runs on the owner's own files (Q-023) changed two parts of "How the page model is asked". SPEC-014's section "Amended after real files" holds the rules and criteria.

- **The transcription is no longer passed as native text to the description.** That made a labelled diagram's description fail the repetition check, because naming long labels is how a diagram is described.
  - A description is now refused for repetition only when the source's own native text (none for a standalone picture) makes up at least half of it.
  - Rejected: cutting repeated paragraphs out of the answer, which breaks sentences and evidence; a prompt asking for structure without labels, which is a new prompt and still needs the labels to name the parts.
  - Cost: a description may restate part of a scan's transcription. The 256,000-character budget bounds it, and SPEC-014 AC-13 measures it.
- **The page reading receives a language code computed by code.** It is never free text or a model call. The code and its delivery follow SPEC-013's Architect's provisional ruling: a shared `language.py`, and a `language=None` argument on each `read` call of `page_reader`'s reader, with one fixed sentence appended. Without a code, the request is byte-identical.
  - Rejected: a pinned copy of the prompt in `visual_input.py`, which would be a second copy of the egress-bearing reader; sending native text to the page model, which would widen what leaves the machine.
