# Verify grounded PDF evidence

From the mdfy-pipeline directory, use the locked development environment and pass a
new private directory under the temporary directory for each run.

```sh
uv run --locked python -B scenarios/check_evidence_genres.py mock NEW_WORK_DIRECTORY
uv run --locked python -B scenarios/check_evidence_genres.py live NEW_WORK_DIRECTORY
```

The live mode uses `gpt-6.1-terra` at the configured OpenAI transport and takes
`OPENAI_API_KEY` from the process environment. The runner generates every PDF
from fictional text or pixels. It launches the ordinary standalone service and
uses the HTTP submit, read and changes operations. Work directories retain
synthetic inputs, SQLite state and logs for inspection.

The technical fixture contains a title, byline, approximate publication date,
a technician, an observation and a different date for an experiment. The fiction
fixture contains a printed title and byline, a character's claim and a story date.
The anonymous fixture has a named participant, an event date, and instructions
printed as document content. The mixed fixture contains a calibration display
with the number 731 embedded in the pixels. The sparse fixture contains only a
page number.

Inspect the source, final Markdown and SQLite note independently. The verifier
recovers the unmarked body from its paired markers, validates the Contents links,
and slices each quote using its published UTF-8 byte offsets. Native quotes are
also checked against the source page as extracted by PDFium. Visual evidence
points to accepted local page-model output. The live trace must show exactly one
discovery and one synthesis call for each of the five short documents, with one
additional page request for the mixed fixture. Durable event units and the final
note digest match the corresponding service operations. Evidence is stored in
the note and the service opens no graph store.

The controlled provider sends valid records alongside a fabricated author, a
person appearing only in a factual sentence, an invented quote and the same quote
appearing twice. The verifiable records survive and the others are omitted. The
scan exposes its visual evidence and credit while native description skips it.
The mixed visual text and evidence do not enter either text request. A malformed
claim and a provider refusal during synthesis each leave the converted base note
and its digest as the only note written in the attempt. The failure trace and
durable unit agree on the failing stage and reason.

## Verified on 2026-11-20

The real-provider run completed all five fixtures. The technical document had two
sections and two grounded claims, with its printed title, author and approximate
date. The fiction had two sections and two claims, with its title and author.
The character's words remained attributed to the character, and the story date
did not become a publication date. The anonymous document had one section and
two claims, with no bibliographic credits. The mixed page had one section and
two claims, one from its native text and one from the page model. The sparse
fixture had one section with neither credits nor claims. The service made ten
text calls and one image call.

The controlled scenario passed. All seven whole-book section-map scenarios
and all five mixed-PDF recovery scenarios passed with the expanded response
schemas. This includes the deliberately trickling provider, which timed out at
90 seconds while leaving the next item able to complete.

The separately authorized watched-folder run covered 15 source pages and
produced 14 linked sections. It found three native bibliographic credits and
75 located statements, including 28 from native passages and 47 from the six
visual pages. The egress receipt recorded six image calls, one discovery,
one synthesis and zero unauthorized requests. All four previous reading
probes still reached their source passages. Both the document summary and
the corresponding late section retained the causal explanation in the
fourth probe, with an attributed native statement and exact source quote
on page 13. The section summaries ended in complete sentences and measured
244–320 characters.

The verifier independently matched the final export to the Host receipt,
SQLite, the body and the two completed units. Local replay with the final
validation code reproduced the credits, every section and all statement
locations from the original source and persisted visual answers. The source
PDF and the previous section-map export retained their accepted hashes. The
source, exports and private reading probes remain outside version control.
