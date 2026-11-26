# Docling picture placement before enrichment on development

Use the same two invented files as in the extraction comparison. The Word document has a
Russian scan between two labeled paragraphs. The PDF has one bitmap diagram and one vector
diagram, on consecutive pages with separately labeled paragraphs before and after the images.

Give the isolated host a fresh data and blob directory, a separate interpreter with Docling
2.99.0 and cached layout weights, and ordinary configured page and text model roles.
Set `MEMORY_OS_DOCLING_PYTHON` to that executable and `MEMORY_OS_DOCLING_ALLOWED_SHA256` to the
comma-separated SHA-256 of the two invented files. Use an empty Chrome profile. Upload both
through Upload file, wait for Ready, and open the file's Note panel. Check Brief and Contents,
the original neighboring paragraphs and the visual blocks. For the PDF, check both page
ordinals and both boxes in the note header.

## Observed

On 26 November 2026 an independent Verifier ran Chrome 158 with both model roles on OpenAI.
Both rows reached Ready and reported Converted and enriched. Word's scan transcription and
both PDF diagrams were at their source positions. The visual checks covered the Word control
code and the order, direction and values of the two diagrams. Both guides contain Brief and
Contents. The browser views, SQLite and host export held matching note hashes.

Docling extraction was recorded for conversion and replay. The Word mixed request returned
`model_abstained`, and the scan retry was accepted. The two PDF mixed requests were accepted.
All four `PAGE_MODEL_STARTED` events preceded the corresponding convert `RESULT_COMMITTED`.
Description verified provenance, made three text requests per file, and committed both notes
without any further picture request. The service dependency lock was left as recorded.
