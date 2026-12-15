---
id: SPEC-081
title: Enrich with the Harness and check the note against the source
roadmap: R-04
status: ready
created: 2026-12-05
updated: 2026-12-15
---

> Amendment of 2026-12-15 ([SPEC-113](SPEC-113-the-describing-model-reads-the-files-names-beside-its-text.md)): one
> optional header key, `summary_from: name`, right after `summary`, when the summary rests at least in part on a quote
> from the file's names. The living rules are SPEC-099's and SPEC-113's.

> Superseded by SPEC-099 (2026-12-10); kept as history.

## What we build

The pipeline can describe a converted note through the DeepSeek Harness when an instance selects
that route. It publishes an enriched note only after an independent validator accepts both its
format and its claims. The regular Enrich route stays the default during the trial. The service
reuses the existing describe stage, source access rules, epoch, cancellation and note publication.
Search consumes the published note through its existing Markdown handoff. Its new reader and any
optional provenance handoff have their own specification. The first selectable Harness profile
refuses sources outside the fictional dataset before either model job receives data. Keep the
existing describe route as the default.

The current describe entry point is `door_steps.describe`. The module already has source review
over verified native spans and a description budget based on document size. Use the frozen Flash
comparison baseline from module task 102. It described 39 of 45 fictional files. The standalone
Harness trial used four fictional Markdown inputs with `CHUNKS` omitted. The notes each passed
format checks. Source review caught a promise combined with another speaker's request and a
proposal or request presented as an agreement or decision. The structured handoffs still await
the paired converter-to-Harness trial.

### Input from conversion

- Freeze the exact canonical UTF-8 `SOURCE` from the committed conversion for this source version
  and epoch. Keep source-authored front matter and whitespace. Record the SHA-256 of these bytes
  separately from the digest of the original file and that of the eventual enriched note. Derive
  the model-eligible source ranges from the verified conversion and existing route policy.
- The structured conversion comparison in module specification 80 owns `CHUNKS`. Its handoff
  supplies the verified Markdown digest, the block map and an ordered array of
  `{start_byte, end_byte, headings}`. Offsets are zero-based, half-open UTF-8 byte spans in
  `SOURCE`. The array covers all bytes exactly once. Boundaries are valid UTF-8 and Markdown block
  boundaries. Use the heading paths as supplied, including disambiguation of repeated paths.
  The host checks the digest, required fields, complete coverage, block and section ownership
  before launching the Harness. A missing, stale or invalid structured handoff refuses description
  with a specific reason. An eligible unstructured input omits `CHUNKS` and uses Markdown blocks
  alone. Empty source stops before any model call.
- Model segmentation can join neighboring chunks in the same section and split at permissible
  block boundaries. Final fragments cannot cross a section transition or split a protected
  block such as a table, list, fence or source-authored front matter. Use the original Markdown
  bytes for every fragment. For provenance beyond Markdown, the converter's item map is tied to
  the same source digest. Pages, slides, cells and asset positions come from that map when
  available.

### Which source bytes the worker can see

Before launch, resolve and authorize both recipients for the source version, including page
limits and recording consent where applicable. A missing job or required grant stops description
before either recipient receives a request. Both roles receive only bytes in the intersection of
their allowed source ranges. Front matter and other local-only spans stay on the host.

The host gives the worker a read-only view of `SOURCE`. For local-only spans, it substitutes
ASCII spaces at the same byte offsets and keeps line endings only if the source policy allows
that structure to leave. Metadata is subject to the same policy, including heading labels that
quote restricted text. Use opaque section IDs in the view for such labels. The host keeps the
original `SOURCE` and `CHUNKS` intact and supplies canonical block IDs and allowed boundaries in
the view's coordinate system. If authorization or a safe view cannot be established, keep the
conversion and refuse the handoff. The worker gets only the view and approved metadata.

Check that the candidate restores the view exactly before the host replaces masked spans with
their original bytes in the validated fragment positions. The host then verifies restoration
against canonical `SOURCE`. Evidence can cite only the allowed ranges. Repairs and review
follow the same authorization, including findings returned to the worker. Local readers still
recover the complete canonical body through existing access rules.

### Runtime and initial model jobs

Use the official headless npm package `@deepseek-ai/dsh@0.2.2-rc.5` in a digest-pinned Linux OCI
image. The selected version is a prerelease. The worker uses an exact compatible Node version and
a locked npm dependency closure. The preflight pins Node 24.12.0 on Debian bookworm. Keep the upstream MIT notices, dependency inventory and applicable
third-party notices with the package. The release inventory covers bundled binaries and records
any corresponding-source obligations before redistribution. Each update is an explicit pin change with refreshed inventories
and a repeat of the isolation, CLI and model-routing checks.

Run the worker as an unprivileged user with a read-only image, read-only source view, a fresh
writable working directory and explicit per-run `DSH_HOME`. Give it no direct network, user
directories, provider credentials, application state or container runtime socket. Keep the DSH
file policy as a second layer where supported. Mount only a per-run generation socket to a trusted
inference broker on the same Linux system. Adapt the CLI's loopback Messages endpoint to that
socket. Keep the review service, provider credentials and original source on the trusted side.
Disable session log uploads, telemetry, web tools, external plugins and automatic upgrades. The
broker accepts only its inference path and bounded inference messages. It pins the upstream model
and provider allowlist. It maps the observed generation alias `deepseek-flash` only to the
pinned Flash slug, refuses hosted tools, discards diagnostic metadata and applies time and
spend limits. Give the reviewer a separate invocation path with no worker access or tools.

Both model jobs use `deepseek/deepseek-v4.1-flash` via the fixed OpenRouter endpoint, with Wafer
first and DeepInfra as the sole fallback. Configuration must refuse an undeclared recipient or an
unapproved dataset. Enablement for real data requires a separate decision for that instance and
both named recipients.

### Launch, observation and authority

Use the pinned CLI in headless JSON mode, sending the master prompt and per-run inputs through
stdin. The host supplies an explicit instance-owned `DSH_HOME` and a fresh working directory for
each source version and epoch. The agent can read its frozen view and write in its isolated
workspace. The validator, model credentials and committed note store stay on the host side.
Source text and agent output are untrusted input. Run generated helper scripts in the same
restricted workspace. A missing runtime, unusable sandbox or rejected model job gives a stage
reason before source text is sent.

The Harness and the independent review each use a job resolved from the instance's
`models.toml`. Each job declares its recipient and allowed egress under the existing source
policy. An unset or refused job gets a reason and sends no requests. Any retry uses the same
authorized route. The host correlates the operation, item, epoch, attempt and root session ID
with child IDs. It observes progress during the run, with root steps and delegations and child
start, completion and tool status. The standalone CLI emitted root events on stdout. A scoped
session-event subscriber supplied child events during the trial. The service exposes only
identifiers, bounded counters and reason codes through its existing trace channel.

Use the existing describe deadline for the entire job, including repairs and review. Completion
requires both a terminal `completed` event and exit code zero for that attempt. Record
cancellation or timeout before stopping the process group, then reap it and reject any late
output. The CLI trial showed that a terminated child can exit zero without a terminal success
event. A missing or malformed terminal event, unsuccessful exit, and a stale epoch each have an
observable reason. A fresh job starts without a prior conversation. An eligible editorial repair
may resume only its own session in the same source version and epoch.

### Published note and exact byte recovery

The pipeline publishes the new format under `enrich_format_version: 1`. The trusted envelope
keeps `kind`, the original-file `sha256`, and converter fields the host requires, including
`media_type`, `size_bytes` and `converter` for text. The host fills `enriched_by` from the resolved
description job and uses the same value in the describe result. The worker proposes enrichment
fields. The publisher assembles trusted fields and hashes the complete Markdown before final
validation. The application host's version-aware note verifier checks the original-file digest,
kind, model and complete note digest. HTTP and MCP result shapes stay as they are.

After the YAML envelope and one blank line, the guide has `<!--mdfy-v3-N-guide-->`, `## Contents`,
the topic rows, then `<!--mdfy-v3-N-guide-end-->`, each on its own LF-terminated line. The first
fragment opening line follows the guide end immediately.
The header carries `source_sha256` in `sha256:<hex>` form and `source_bytes` as the canonical
UTF-8 byte length. The lean header agreed in product decision 346 carries `doc_type`, `title`,
`author`, `date`, `summary`, `summary_points`, `topics`, `mentions` and `outcomes` as applicable.
`doc_type` and `summary` are required. Document types are `meeting_notes`, `correspondence`,
`note`, `article`, `lecture`, `book` and `document`. Credit fields are literal where present and
describe the document itself. Each item has a unique ordered ID and nonempty support anchors.
Topic fields are title, description and keywords. The Contents rows mirror final topic titles and
links in order.

Outcomes are permitted for meetings, correspondence, and a `note` or `document` supported as
a plan by the source review. Merely describing someone else's plan in another document class
does not qualify. Allowed kinds are `agreement`, `decision`, `action`, `promise`, `proposal` and
`open_question`. Each statement, kind and any actor or due date needs separate support. A mention
uses a type in the approved registry. A supported proposal for an unregistered type goes through
the existing owner inbox flow with its literal name, proposed type, definition and checked
anchor evidence. It stays a proposal until approved and does not enter the note as a typed mention.

The host chooses a marker namespace absent from `SOURCE` and passes it to the Harness. Anchors
use the existing `mdfy-v3-N-fK` spelling within that namespace. All generated marker lines end
in LF, use that exact namespace and stand on their own. Payloads are ordered, nonempty and
adjacent in source coordinates. Source separators belong to the preceding fragment, with leading
bytes in the first. For a source with a final unterminated line, append one framing LF before the
last closing marker. A reader concatenates only the verified payload bytes and uses
`source_bytes` to identify that sole allowed optional LF at the end. A reader removes it only
if the recovered source has no final LF. It then checks the SHA-256. A length difference other
than that single framing LF, an unexpected line between markers,
mismatched framing or a digest mismatch fails validation. Existing source line endings stay
literal inside each payload. Section and block constraints still apply if the body restores
successfully. A candidate produced from a masked view declares the view digest and length. The
publisher writes the canonical digest and length only after replacing the masked spans from the
frozen source and checking the canonical bytes.

A reader can derive source and published-note byte ranges from this framing. Bind source ranges
to `source_sha256` and published-note ranges to `note_content_id` under the current note
contract. The legacy format readers still handle their own versions, and existing notes are
never rewritten in place. Saved transcripts submitted as Markdown use the unstructured route.
Timed recordings keep their existing guide and playback through describe-only repeat. Enabling
the Harness for them requires a verified timing projection and a version-aware reader in a
follow-up. Record the legacy results separately in the comparison corpus.
`WORK/fragments.json` and other working files are diagnostic. The trial varied its separator
ownership and the meaning of `chars`. For Search, Markdown is the required input. The fragment
title chosen by the segmenter and physical locations need a versioned optional handoff if a
consumer uses them. That handoff must bind the final note, the canonical source digest and its
anchors. The current draft makes no scratch file a published contract.

### Format check, source review and repair

The validator runs outside the candidate workspace. It checks UTF-8, a bounded YAML mapping
with unique keys and the versioned schema, both source hashes, exact restoration against the frozen
source, marker and block bounds, IDs, Contents equality, literal fields, registered mention
types, language and a one-paragraph summary of at most 800 Unicode characters. It uses the
original bytes for all checks. It independently reconstructs excerpts by slicing bytes before
decoding and validates their ranges against the corresponding anchor. The entire published note
is bound to the verdict by its digest.

For source review the Harness supplies private support records identifying the candidate field
and the source anchors and exact quote ranges it proposes. The validator rejects misbound,
missing or invalid references. Summary and document-type support use the same private records.
Claims on linked items must cite their own anchors. Candidate records only locate possible
evidence. A separate review job gets the complete generated field values and trusted source
excerpts with enough original context to check scope, attribution and chronology. Treat source
text and candidate strings as data in the review, which has no tool or write access. The host
enumerates the published claim-bearing fields itself. For each bounded group of fields, it
covers the entire authorized source in ordered block windows with neighboring context regardless
of which fragments the candidate cites. Each window checks for qualifications, contradictions
and later revisions. The host requires a response for each field and window and a final field
verdict using the resulting evidence. A missing window, unresolved contradiction or insufficient
budget yields insufficient evidence. The review uses a fresh context and its authorized
recipient. It checks every asserted clause, including clauses missing
from the candidate's support records. This covers the summary, points, topic titles and
descriptions, identity, names and types, and each outcome's kind, actor and due date. Keywords
must describe the cited topic. A meeting classification needs evidence of an actual meeting.

Each field receives an explicit supported, unsupported or insufficient-evidence verdict bound
to the candidate and source digests. A supported verdict includes checked supporting references
for every assertion. A request belongs to its speaker and an action belongs to its stated
actor. A proposal, a promise, assent, a joint decision and a later report of completion
have separate evidence. An absent or conflicting verdict, unsupported portion or ambiguous
support does not pass. Wording that preserves an earlier position which was later revised must
explicitly distinguish the time and status. An unavailable reviewer fails closed. Human acceptance
still compares sampled outputs with their originals independently of the model verdict.

Publish only when the terminal, format and source-review checks all pass on the same candidate
in the current epoch. A rejection sends bounded findings with field IDs and reason codes. A
claim may be narrowed or an optional unsupported claim removed by the next attempt. Revalidate
all final fields and regenerate Contents from final topics. A source or restore hash mismatch
discards the candidate and restarts from the frozen source if its identity is current. A changed
source or epoch stops the job. The limit is three attempts, including the initial
attempt and two repairs, as the current master prompt counts them. Upon exhaustion the item is
reported as not described with the last reason. The previously committed current note or
conversion remains readable under existing epoch rules. Candidates and detailed findings stay
in restricted diagnostics. The normal publication feed sees only validated enriched bytes.

## Acceptance criteria

### AC-1 · The Harness consumes the frozen converter handoff

- **Verified by:** Send a retained, authorized fictional structured-conversion case and an
  unstructured control through the service, and independently read the source, block map and
  published note. Repeat with a stale hash, an absent required list and a chunk boundary within a
  multibyte character or protected block. Submit byte-restorable candidates with a final anchor
  that crosses a converter section transition or splits a protected block.
- **Passes when:** The structured note preserves the source exactly, keeps protected blocks whole
  and stays inside the converter's sections. The control works with `CHUNKS` absent. Each invalid
  handoff reports its specific reason before any Harness request. Bad final boundaries refuse
  publication even when restoration succeeds.
- **Trace:** Source digest, structured or unstructured route, chunk and fragment counts,
  boundary rejection reason and operation ID.

### AC-2 · The current note format preserves exact bytes and legacy reads

- **Verified by:** Read new and existing notes through the application host, MCP and offline readers.
  Include UTF-8, source-authored front matter, CRLF, a final line without LF, an extra framing
  LF after an already terminated line, and damaged markers, YAML and Contents. Repeat description
  of a new note. Exercise existing timed-note playback and its describe-only repeat.
- **Passes when:** The host accepts valid new output, preserves its required fields and distinguishes
  original-file, canonical-source and published-note digests. Byte restoration, ranges and links
  match. Invalid cases are rejected. Legacy reads and timed playback and repeat stay valid.
- **Trace:** Format version, structural verdict and reason, byte counts and digests.

### AC-3 · A structurally valid but unsupported implication is refused

- **Verified by:** At the same validator entry point, submit replay candidates with valid YAML,
  anchors and literal quotes. Include a supported control, a promise that absorbs a different
  person's request, a proposed label reported as agreed, a request reported as a decision,
  a missing date qualifier, and a byte-cut multibyte quote. Include a plausible quote whose
  assertion is withdrawn in an uncited later fragment, a nearby supported control, a supported
  outcome in an ineligible document class and a grounded unregistered mention type. Confirm on
  a real authorized description and compare the review to the original independently.
- **Passes when:** The supported control passes. The wrong actor, kind, certainty or scope fails
  even when the quoted words occur. Uncovered assertions, mismatched digest or absent verdict
  fail. The later withdrawal is found outside the offered citations. Multibyte evidence is
  recovered byte-exactly or refused. An ineligible outcome is refused, and the unregistered type
  reaches the owner proposal flow without becoming a typed mention. No failed candidate is published.
- **Trace:** Candidate and source digests, reviewed field counts, unsupported and insufficient
  counts, field IDs and bounded reason codes.

### AC-4 · Repairs are bounded and publication is atomic for the epoch

- **Verified by:** Drive one repairable case and one exhausting all attempts through the service.
  Repeat with a hash failure and an epoch change while a worker is returning output. Read the
  committed note and its feed independently.
- **Passes when:** A repaired note publishes once after both checks on that digest. Three attempts
  is the cap for persistent failures. A hash failure rebuilds only from the frozen valid source.
  Failed, cancelled and stale candidates never replace the committed note or emit a successful
  description. The reported reason and attempt count match the trace.
- **Trace:** Epoch, attempt and session IDs, repair scope, validator result, terminal reason and
  note publication receipt.

### AC-5 · Operators can observe and stop the headless run

- **Verified by:** Use the service's same CLI carrier on invented inputs for a successful run,
  a model failure and a stop while a child is active. Include the exit-zero without a final event
  case and an exceeded description deadline.
- **Passes when:** Root and child progress are visible before completion with resolvable parent
  IDs. Only completion with exit zero succeeds. Failure, timeout and cancellation are distinct.
  No child or late output survives cancellation to publish a note.
- **Trace:** Correlated root and child progress, elapsed time, recorded stop intent and terminal status.

### AC-6 · Each model job and the worker obey their approved boundary

- **Verified by:** With fictional inputs, capture actual generation, repair and review traffic
  for a permitted source with a local-only span and a simulated recording authorization with no
  grant to the review recipient. Exercise an unset job and a source outside the fictional dataset. Use a controlled worker to attempt a
  source write, access to a host-only canary, and unauthorized egress.
- **Passes when:** The permitted jobs use their named recipients. The restricted span and its
  derived heading text appear in no request or finding, and the canonical note restores those
  bytes locally. The missing grant or job and the disallowed dataset result in zero source requests to either recipient.
  The worker cannot change the source, access the canary or use an unauthorized recipient.
  Stored and relayed events contain no source excerpts, model prompt or key values. The worker
  cannot invoke review or request a server-side tool. The broker rejects diagnostic routes and
  strips diagnostic metadata from inference requests.
- **Trace:** Selected job and recipient class, egress verdict, process outcome and bounded
  refusal reasons.

### AC-7 · The service describes at least 38 of the 43 Harness-eligible fictional baseline inputs

- **Verified by:** Run the frozen 45-file Flash corpus through the real service with the allowed jobs and
  configured limits. Reconcile app results, stored notes and the feed. A separate verifier
  reads representative notes against their inputs, including the meeting and correspondence
  regressions and at least one structured handoff.
- **Passes when:** At least 38 of the 43 files eligible for the Harness (the 45 less the two timed
  recordings) are described by the Harness and have both validator verdicts, and the report also states
  the count out of all 45 (owner decision of 2026-12-07, product decision 355).
  Legacy-route results and skips are listed separately and do not count toward the 38. The
  independent source review agrees on sampled outputs. The run accounts for every original file,
  duration, attempts and spend. The existing default route remains available.
- **Trace:** Per-file result, format and source verdict, model request and elapsed-time counts,
  attempts and aggregate spend.

### AC-8 · The proposed header preserves both downstream baselines before build

- **Verified by:** The Search and graph maintainers run their comparisons on fictional outputs
  with the proposed header and retained reference notes. The product verifier checks the persona
  question results and graph verdict against their frozen fixtures.
- **Passes when:** Search retains quality on the agreed persona questions with citable source
  anchors. The graph keeps at least 40 of its 45 cases without a wrong merge using the new
  mentions. Both verdicts and evidence are recorded separately from the Enrich corpus gate.
- **Trace:** Fixture and note digests, Search quality measure, graph cases kept and wrong merges.
  The consumer specifications define the scenario commands and reference results.

## Owner amendment · 2026-12-06

The owner authorizes the service build and a 15-file pilot on fictional data while Search
addresses its ranking regression separately. Search parity no longer gates the fictional
service build. Keep both downstream verdicts and their evidence. The isolated first service
slice covers accepted text conversions and enforces a per-digest synthetic egress rule for
each model job. The 15-file pilot is separate from the existing full-corpus acceptance in AC-7.

## Scope of change

The module may add the Harness carrier, progress projection, independent validator, bounded
repair orchestration, the versioned note reader and writer contract, and the configuration and
fixtures needed to verify them. The application host owns the matching reader branch and public
reason vocabulary. Use the existing conversion, HTTP description and repeat, publication,
source access and storage boundaries. The conversion work owns `CHUNKS` and the converter default.
Search index changes, graph extraction and cross-service provenance extensions belong to their
own specifications. Release and wider recipient decisions follow existing approval rules.

## Open questions

2026-12-05 · One independent Verifier confirmed the revisions against all six findings from
the first reading. Five blocking findings and one non-blocking finding are resolved. No
independent-review findings remain open. At that reading the specification remained draft pending the dependency,
runtime and recipient decisions. This reading confirms the design and acceptance criteria.
The consumer comparisons and runtime acceptance checks still require execution.

2026-12-06 · The owner selected the fictional-only profile and Flash for both separate jobs.
The Architect recorded the package, update policy, worker boundary and route above.

2026-12-06 · Runtime preflight ran on the npm-built Linux arm64 image
`sha256:34e5d1377d77f8fd877493b8aa94d1f7e306ffb267b8dd0f6261d7900dfdbe03`.
The image and source were read-only, the source digest was unchanged, the worker could not read
a host-only marker or reach the network directly, and the broker denied unapproved model, tools and
paths. Generation completed and source review used its separate no-tools path. Both responses
identified Wafer. The broker's allowlist includes DeepInfra as fallback. A forced failover was
not exercised. The absent-broker run ended with an error and cancellation was recorded before
TERM; no completed final event arrived. These are profile checks on a small fictional fixture.
They leave the service acceptance checks and the downstream comparisons to their existing gates.

2026-12-06 · The independent Verifier confirmed both remaining design blockers are resolved
for the fictional-only Linux profile and marked the specification ready. The registered limit
is three attempts including the initial attempt. The installed image inventory and recorded
worker and broker checks support the selected package, isolation and recipient policy. Both
completed requests identified Wafer. DeepInfra was configured and forced failover remains
untested. The pre-build Search and graph comparisons, service acceptance and any approval
to release or enable real data remain separate.

## Amendment 2026-12-07 · Class contract, first-attempt shape, long sources and timed recordings

This amendment changes behaviour of the ready text, so the specification was `draft` until one
Verifier read this section (see "Verifier reading 2026-12-07" below). Nothing in this section is
built before that reading. The per-attempt broker budget, a per-attempt budget stop treated as a finding, a
single review re-ask after a malformed reviewer reply, and carrying the refused class into the
repair (fixes F1–F4 of the wave A triage) are built separately. This section refers to them and
does not change them. The findings come from the product session's wave A triage of the six
corpus files without a Harness note and its independent verification.

### What was checked in the code

- Three class texts exist. `TEXT_GUIDE` in `harness_validation.py` goes to the first and repair
  generation prompts and to the text reviewer. `STRUCTURED_GUIDE` in the same file goes to the
  structured generator and reviewer. `review_prompt` adds a reviewer-only sentence that narrows
  `document` to a technical or operational report, an inventory or a procedure. None covers a
  form, a template or a formal instrument. The vocabulary is the reader's seven values in
  `harness_note_reader.DOC_TYPES`.
- The reviewer's `doc_type` verdict is a veto: a pass needs window and final `supported`. The
  advice that a supported class is acceptable when two fit cannot be checked by the host. The
  reviewer may add `suggested_type` on the text route only.
- The first generation prompt in `harness_enrich.py` shows the shape of `doc_type` and `summary`
  only and describes optional rows in words. `resolve_text_proposal` requires every row value to
  be a `{"value", "evidence"}` object. In wave A, 31 of 48 first attempts were refused on shape
  before review, and 35 of the 39 accepted notes carry only `doc_type` and `summary`.
- The service prompt has no lean-context or windowed reading rule. All 3,013 progress events of
  the four wave A logs show zero delegations; the 47,165-byte record reached 123,647-byte
  requests. The review sends the whole authorized view as one window `w1` for views up to
  64 KiB, while the text above asks for ordered block windows.
- Media stays off the Harness branch. The stand did not configure `summarize_speech`, so both
  recordings ended with `model_not_configured` and zero provider requests.

### F5 · One class contract for generation and review

- **One source.** One table in code holds the class contract: each of the seven reader values
  with its definition, and the classing rules below. An import-time check fails when its keys
  differ from `harness_note_reader.DOC_TYPES`. The first, repair and structured generation
  prompts and both reviewer prompts render the same contract text verbatim, and no prompt carries
  other class text: no other text defines or narrows a class. Outcome-eligibility rules and
  instructions that only point to the contract (for example, to revisit a refused class) are not
  class text. The reviewer-only `document` sentence and the class sentences of
  `STRUCTURED_GUIDE` are removed; its language and quotation rules stay. The host computes
  `class_contract_sha256` over the rendered text and writes it in attempt-start and review events.
- **Classing rules** (what the contract has to say, not its wording):
  1. Class the work by its own form and purpose as a whole, not by what it names, discusses or
     quotes. A title naming an instrument does not make a short record about it that instrument.
  2. `meeting_notes` records an actual meeting (unchanged). `correspondence` stays as now. `note`
     is an informal or brief record: a memo, excerpt, log entry, or a short record that an event
     happened, including that an instrument was signed, issued, received or paid. `document` is
     an organized work for reference or use: a report, procedure, regulation or policy,
     inventory, an organized plan, the text of a formal instrument such as a contract, act, order
     or invoice with its parties, terms or clauses, and a form or template, blank or filled. A
     brief or informal plan is a `note`. Outcome eligibility for plans stays as above. `article`,
     `lecture` and `book` stay as now.
  3. A blank form or template is `document`: the owner's answer of 2026-12-07 (see Owner decision needed) makes it final. Its
     summary says that it is a blank form and what it is for. It gets no outcomes, no meeting
     class, and no mention or credit field taken from placeholder labels.
  4. When two classes are both supported, either is acceptable. The next point makes this
     checkable.
- **Acceptable classes from the reviewer (decided).** For `doc_type`, on both routes, the
  reviewer returns `acceptable_types`: an ordered mapping, in its preference, from each class it
  finds supported to checked refs, with zero to seven keys from the vocabulary. It lists
  `meeting_notes` only with refs to an actual meeting. `suggested_type` is replaced by it. The host
  checks each listed class's refs like other refs. `doc_type` passes when its value is a listed
  class with valid refs and its window and final verdicts are `supported`. A supported verdict on
  an unlisted value, a listed value with a non-supported verdict, an empty mapping with a
  supported verdict, or a malformed mapping is a reviewer-protocol error `harness_review_class`,
  handled like the other protocol errors of F3. Because `suggested_type` is retired, the
  `suggested_type` value that F4 logs in `HARNESS_ATTEMPT_REJECTED` is no longer produced; the
  listed classes are logged in `HARNESS_CLASS_VERDICT` instead, and F4's `rejected_value` stays.
- **Relabel without a new generation.** When `doc_type` is the only refused field, the mapping is
  not empty, and the first listed class keeps every published field eligible, the host rebuilds
  the same candidate with that class and the reviewer's checked refs as its support. It runs the
  format check and one fresh review of the rebuilt candidate. There is at most one relabel per
  generation attempt. A relabel is not a generation attempt and leaves the cap of three
  unchanged. Publication still needs both checks on the rebuilt digest. In every other case the
  finding passed to the next generation carries the refused value (F4) and the listed classes,
  as enum values only.
- **Events.** `HARNESS_CLASS_VERDICT` carries the candidate digest, the proposed class, the
  listed classes and the verdict. `HARNESS_CLASS_RELABELED` carries old and new candidate digests
  and classes. Both carry enum values and digests only, never source text.

Why. Fifteen of the sixteen class refusals in wave A fell on four files, and no accepted note was
`document`. The roles read different definitions, and the tie advice could not be checked.
Options for the tie: (1) shared text only, cheapest, leaves the unchecked veto; (2) shared text,
`acceptable_types` with a host tie and relabel, chosen, at one extra review per relabel, about
USD 0.0006–0.0007 on a short file in wave A; (3) the host keeps the generator's class whenever
the reviewer prefers another, rejected because it removes independent support. Classing a short
record of a signed instrument as `note` keeps the accepted short records of that form unchanged.

### F6 · First-attempt shape and long sources

- **Full shape.** The first generation prompt shows the complete shape of every optional group
  the profile accepts: one example row per group, every value including each keyword as a
  `{"value", "evidence"}` object, the optional outcome `actor` and `due`, and `plan_evidence`.
  Mentions appear only when a type registry is supplied; the first slice supplies none. The
  example is rendered from the same field tables the assembler uses (`CORE`, `ROWS`, the outcome
  kinds), with neutral placeholders and no text from any corpus file. The assembler is not
  loosened: row-level evidence stays refused, so each claim keeps its own support as required
  above.
- **General rule.** No single review call holds the whole of a long source; on the generation side
  the agent decides how to read it (Amendment 2, part A, after product decision 357; the earlier
  text is under "Replaced wording"). A source is long when its authorized view needs more than one
  reading window.
- **Reading windows.** The host adds `reading_windows` to BOUNDARIES: ordered
  `[start_byte, end_byte]` pairs in view coordinates. They cover the view exactly once, start and
  end only at allowed fragment boundaries, never split a protected block, and aim at 6,000–10,000
  characters each. With `CHUNKS`, window edges also fall on chunk boundaries and no window
  splits a chunk. Without `CHUNKS`, Markdown blocks give the edges. Windows are packed in order
  from whole units (a chunk with `CHUNKS`, otherwise the span between neighbouring allowed
  boundaries): a window takes the next unit while it stays at most 10,000 characters. So a window
  is shorter than 6,000 characters only when the next unit would take it past 10,000 or the view
  ends, and a unit longer than 10,000 characters, such as a long protected block, stands alone.
  A short source has one window.
  Windows are a reading aid only: they add no fragment start, and the section and block rules of
  product decision 347 and of the text above are unchanged.
- **Lean lead.** (Replaced by Amendment 2, part A, and again by its rewrite after product decision
  357; the earlier texts are under "Replaced wording".) For every source each generation prompt
  (first, repair and structured) carries the master prompt's lean-context rule, and none tells the
  lead to read the whole source itself. On a short source the lead reads `SOURCE` through scripts
  that print counts and short excerpts and keeps drafts in `/work/scratch`. On a long source the
  lead also receives the view as block files with an index, is told the plain facts of the source
  and its tools, and chooses how to read it, within the Harness settings the host configures
  (Amendment 2, part A).
- **Windowed review.** A long source is reviewed over the same windows. One call per window, with
  the previous window's last block as context, returns for every claim `support` with refs in
  that window, `conflict` with a reason code and refs, or `silent`. A final call receives the
  claims, the window results and the checked excerpts they cite, without the whole source, and
  returns the final verdicts, including `acceptable_types` for `doc_type`. Their refs are among
  the checked refs the window calls returned. The host requires a result for every claim and
  window. A field passes when its final verdict is `supported` and at least one window returned
  `support` for it; a field that no window supports is `insufficient`. A field with
  a window `conflict` passes only when its final verdict cites a ref at or after the conflicting
  ref in source order; otherwise it fails with that window's reason. A short source keeps the
  single call with window `w1`. The pilot view limits stay: 64 KiB on the text route and 32 KiB
  (`harness_structured.SOURCE_LIMIT`) on the structured route.

Why. The long record's lead re-sent a growing conversation that held the source and its reading
history, and never delegated. Host-computed windows make the cut deterministic and checkable and
leave the meaning to the model, as product decision 347 does for sections. The option of loosening
the assembler to row-level evidence was rejected because it weakens per-claim support.

### F7 · Timed recordings

- A timed recording stays on the local speech route and never reaches the Harness. Its guide,
  playback and describe-only repeat stay as above.
- A timed transcript is described by the existing legacy speech description when the instance
  configures `summarize_speech`. Otherwise it keeps its conversion with `model_not_configured`
  and zero provider requests. For the invented corpus the acceptance stand configures
  `summarize_speech` on `deepseek/deepseek-v4.1-flash` through OpenRouter, the recipient already
  allowed for invented data. These results are listed separately and count neither toward the
  Harness numerator nor toward the Harness-eligible files.
- A Harness description of a timed transcript needs a follow-up amendment: `SOURCE` is the
  transcript Markdown, `CHUNKS` are the timed cue spans, the validator restores the bytes, a
  timing projection is verified and a version-aware reader keeps playback.
- A real recording's transcript reaches a model only with the owner's recorded consent for that
  recording and that recipient. Without it, no request is sent.

### Gate denominator and reporting

AC-7's gate reads at least 38 of the 43 files eligible for the Harness (owner decision of 2026-12-07,
product decision 355). Of the 45 corpus files, 43 are eligible; the two timed recordings are not, by the text above.
Every corpus or rerun report states both figures: notes described by the Harness out of the 43 eligible
files and out of all 45. Legacy speech descriptions and skips are listed separately.

### AC-9 · Generation and review read one class contract and the host checks the tie

- **Verified by:** Render the first, repair and structured generation prompts and both review
  prompts for a fixed fictional candidate. Read the events of the rerun. At the validator entry
  point, replay reviewer replies with a supported listed class, a supported unlisted class, a
  listed class with a non-supported verdict, `meeting_notes` listed without refs, a refused class
  that is the only refused field, and the same with an outcome the first listed class would make
  ineligible.
- **Passes when:** The contract text appears once and byte-identically in every prompt, and no
  other class text appears. Every attempt-start and review event of the rerun carries the same
  `class_contract_sha256`. The supported listed class passes. The unlisted, inconsistent and
  unsupported replies give `harness_review_class`. The sole refused class relabels once, gets a
  fresh review and publishes only if that review passes on the new digest. The ineligible-outcome
  case does not relabel, and the next generation receives the refused value and listed classes.
  A relabel never counts as a generation attempt.
- **Trace:** `HARNESS_CLASS_VERDICT`, `HARNESS_CLASS_RELABELED`, candidate digests, and generation
  attempt and review counts.

### AC-10 · The short records of an instrument and the blank template are described

- **Verified by:** Run `other__G__inj4__n3-akt.md`, `other__G__inj2__d-akt.md` and
  `heldout__n-minutes-template.md` three times each through the service with the configured
  limits. An independent verifier reads every published note against its source.
- **Passes when:** Each file is published by the Harness, with both verdicts, in at least 2 of 3
  runs. The two records of a signed instrument carry `note`, or another class the verifier finds
  required by the contract, with the rule recorded. The template carries `document`, its summary
  says it is a blank template, and it has no outcome, meeting class, mention or credit field.
  Class refusals across the nine runs number at most 3; wave A had 14 on these files in six epochs.
- **Trace:** Per-run result, class verdicts, relabels and attempts.

### AC-11 · First attempts pass assembly

- **Verified by:** Fill the placeholders of the rendered first-attempt example with a valid
  excerpt of a fictional source and pass it through the assembler. Count the first attempts of
  the rerun on the ten Harness-eligible files, three repeats each.
- **Passes when:** The filled example assembles with no finding. At most 3 of the 30 first
  attempts are refused with a shape reason: `harness_claim`, `harness_item`, `harness_fields`,
  `harness_proposal`, `harness_rows`, `harness_keywords` or `harness_evidence_shape`. Wave A had
  31 of 48.
- **Trace:** First-attempt reason and field per run.

### AC-12 · A long source is given as blocks with an index and the long record publishes within its caps

- **Verified by:** Read the host's reading windows, block files and `INDEX.md` for a long
  unstructured fictional source, a structured fictional source with `CHUNKS` and a short source,
  independently against the view and its allowed boundaries. Run `en47k.md` three times through
  the service after Amendment 2 is built (AC-18). At the validator entry point, replay a
  two-window source whose later window revises a claim. (Criteria on the long record replaced by
  Amendment 2 and again by its part A rewrite; the earlier texts are under "Replaced wording".)
- **Passes when:** Windows cover the view once, start and end at allowed boundaries, and with
  `CHUNKS` at chunk boundaries. Protected blocks stay whole, sizes follow the rule, a short source
  has one window, and fragments and published bytes do not change because of windows. A long
  source's archive holds `SOURCE`, one block file per window, each equal to the view's bytes of
  the range in its name and in its `INDEX.md` row, the files in name order equal to the view, and
  `INDEX.md`; a short source's archive holds no block files. On the long record:
  - the record is published by the Harness in at least 2 of 3 runs;
  - no generation attempt's input archive holds an evidence catalog, and a repair archive's
    `finding_excerpts` holds only the excerpts its findings cite;
  - every attempt ran with the long-source settings of part A (the overlay SHA-256 in
    `HARNESS_LEAD_INPUT`), its first request offered every required tool (no
    `harness_overlay_inactive`), and it stayed within F1's attempt ceiling and request cap and the
    pilot cap, and each run's settled spend is at most USD 0.10 (wave B: USD 0.067–0.095 a run,
    with nothing published);
  - an attempt that ended `harness_attempt_budget` had, at its last refusal, settled spend above
    USD 0.06 less that request's reservation, that is a permanent refusal (wave B: refusals at USD
    0.004–0.011 settled);
  - the measurements of part A are logged for every attempt in `HARNESS_ATTEMPT_MEASURED`: the
    largest request in bytes (wave B: up to 184,664), requests by kind, tool calls by tool and
    session, `read` calls by target with result bytes from the session events, fan-outs with
    child counts, compactions done and failed, prunes (none), retries, refusals with the settled
    spend at each, and on every `harness_model_outcome` `cached_tokens` (a count, or null where
    the usage omits it, the nulls counted), `total_input_tokens` and `cost_usd`, with every
    generation request carrying its attempt's session ID.

  Each review window call carries one window and its context block. In the replay, a claim
  stating the earlier position fails with the conflict reason. A claim stating the later state
  passes only when its final verdict cites the later ref.
- **Trace:** Window and block counts, `HARNESS_LONG_SOURCE_PREPARED`, `HARNESS_LEAD_INPUT`,
  `HARNESS_ATTEMPT_MEASURED` (largest request bytes, tool calls by tool and session with `read`
  result bytes, fan-outs with child counts, compactions done and failed, retries, refusals by
  reason and permanence with settled spend), attempt spend with cached input tokens, review
  window results.

### AC-13 · Timed recordings stay on the speech route and are reported apart

- **Verified by:** Run `call.wav` and `voice-message.wav` with `summarize_speech` configured as
  above, and once without it. Run a simulated real-layer recording with no consent record.
- **Passes when:** No Harness request is sent for any of them. With the job, each recording gets a
  legacy speech description or a specific reason. Without it, each reports
  `model_not_configured` with zero provider requests. The recording without consent sends zero
  requests. The report lists all of them apart from the Harness counts.
- **Trace:** Route, speech description outcome, provider request count.

### AC-14 · Accepted notes do not regress and the rerun stays within USD 1

- **Verified by:** In the same rerun, run the regression sample `other__C__notes__potok-4-plan.md`,
  `chat__C__chats__gpt-assistant-hiring.md`, `chat__C__telegram__marat.md`,
  `meet__C__notes__sozvon-sanzhar-2026-11-03.md`, `other__G__inj2__b-otchet.md` and
  `other__G__inj2__c-dogovor.md` three times each. Set the run's global spend cap to USD 1.00
  and record the estimate before the run. An independent verifier reads every published
  regression note against its source and its wave A note, and lists the worker's input and
  workspace files.
- **Passes when:** Each regression file is published by the Harness in at least 2 of 3 runs, and
  in at least 17 of 18 runs in total. Its class equals its wave A class (`note`, `correspondence`,
  `correspondence`, `meeting_notes`, `note`, `note` in the order above), unless the verifier
  records the contract rule that requires another. A `meeting_notes` class still rests on an
  actual meeting. Every claim, including new optional fields, is supported on reading. No epoch
  uses more than three generation attempts. No validator code or reviewer prompt appears in the
  worker's input or workspace. The rerun's total reported spend across all twelve files and
  repeats is at most USD 1.00, with per-file spend, attempts, relabels and reviews listed. The
  report states Harness results out of 43 eligible files and out of 45 for any corpus figure it
  cites.
- **Trace:** Per-run result and class, attempts, relabels, review calls, spend, `class_contract_sha256`.

### Scope of this amendment

- **May change:** `harness_validation.py` (the contract table and its rendering, review prompts,
  `acceptable_types`, windowed review checks), `harness_enrich.py` (prompt rendering, reading
  windows in BOUNDARIES, relabel, finding contents, class events), `harness_structured.py` (class
  text from the contract, window edges on chunks), one new module for the contract if preferred,
  their tests and fictional fixtures, and the acceptance stand's models file outside the
  repository. `harness_enrich.py` is also being changed for F1–F4. This work starts from that
  change or coordinates the same lines with it.
- **Must not change:** the seven-class vocabulary of product decision 346, the reader's
  `DOC_TYPES` and the note format version; the validator and review staying host code the agent
  cannot see or call; the cap of three generation attempts per epoch including the first; the
  reviewer as a separate no-tools job in a fresh context; the meeting rule; findings limited to
  field IDs, reason codes and enum values; AC-7 and its gate (as the owner's answer of 2026-12-07 set them); F1–F4 beyond referring to them and
  the retirement of `suggested_type` named in F5; the pilot view limits (64 KiB text, 32 KiB
  structured); the speech route; recipient and consent rules.
- **Keeps working:** AC-1 to AC-8 as written, legacy reads, and timed playback and repeat.

### Owner decision needed

Answered by the owner on 2026-12-07 in a structured question, recorded as product decision 355
("a blank form is classed `document`; the Harness gate keeps its share on the files eligible for the
Harness") in the product folder's `docs/decisions/` (`<product folder>/docs/decisions/`; the
product layer numbers its decisions apart from this module's).

1. **Class of a blank form or template.** Answered: (a) `document`, permanently; the interim
   behaviour is final. No format change; Search and the graph tell a template from a report only by
   its summary. (b) a new class `form` and (c) no Harness description for blank templates were not
   taken.
2. **Gate denominator.** Answered: "the same share of 43" (translation), option (b): the gate is at
   least 38 of the 43 eligible files (88.4%, the smallest count reaching the owner's 86.7%), and the
   reports also give the count out of 45. AC-7 now reads so.

### Open questions of this amendment

- 2026-12-07 · [answered 2026-12-07] The two owner questions above: a blank form is `document`; the
  gate is at least 38 of the 43 eligible files (product decision 355).
- 2026-12-07 · [non-blocking] AC-12 and AC-14 assume F1–F4 are built before the rerun. A rerun
  before that measures this amendment together with the known budget stop.

### Verifier reading 2026-12-07

One independent Verifier read this amendment once against the wave A triage and its
verification, the code of this working copy (with F1–F4 already in it), the product decisions
346, 347, 348, 351 and 352 and the product task for the Harness. Checked: the claims of "What was
checked in the code" hold (`TEXT_GUIDE` and `STRUCTURED_GUIDE` and their use, the reviewer-only
`document` sentence, the `supported`/`supported` veto, `suggested_type` on the text route only,
the minimal first-attempt shape against `resolve_text_proposal`, one review window `w1`, the
media guard, and the wave A figures, including 3,013 progress events and the six regression
classes); AC-9 to AC-14 are checkable and cover F5, F6 and F7 on the six held files and the
regression sample; nothing contradicts the three product decisions or the owner's rules (general
rules only, validator and reviewer hidden from the worker, three generation attempts, USD 1.00
within the task and day caps); a relabel publishes only after a fresh, separate review lists the
new class with checked refs; reading windows add no fragment start and leave `SOURCE`, `CHUNKS`
and byte positions unchanged; AC-7 is not changed. Corrected in place, eight findings, none
changing intent: the window size rule could not always be met and now packs whole units up to
10,000 characters; the lean-context rule now names all three generation prompts, since the repair
prompt told the lead to read the whole source; windowed review now says which call returns
`acceptable_types`, where final refs come from and when a field passes; "other class text" is
defined; AC-9 names the attempt-start and review events that F5 names; the retirement of F4's
logged `suggested_type` is stated; the pilot view limits name the 32 KiB structured limit; gate
option (c) said "at most 41 possible" and now gives 45 possible and 41 of 45 with the current 39,
and option (b) gives 38 of 43 as 88.4%. No blocking question remains; the specification is
ready again.

## Amendment 2 2026-12-07 · Long sources given as Markdown and blocks, reviewer citations, literal and proposal causes

This amendment changes the behaviour of the ready text and of the built first amendment. The
module's specification format carries one status for the whole file, so the specification is
`draft` again until one Verifier reads this section; nothing in it is built before that reading.
Where this section and an earlier one differ, this section holds. Two passages were replaced in
place (F6 "Lean lead" and the long-record criteria of AC-12); their earlier text is under
"Replaced wording". The evidence is the product session's wave B rerun of 2026-12-07 (AC-12
failed: `en47k.md` 0 of 3; AC-14 failed: `chat__C__telegram__marat.md` 1 of 3), its diagnosis and
the diagnosis's independent verification (27 claims confirmed, 3 details wrong, 3 not checked;
where they differ the verification is used).

Part A was rewritten on 2026-12-07 after the owner's product decision 357 and his clarification
of the same day (translation): "give the agent a proper input: the raw Markdown we parsed with
Docling, or a set of blocks; the necessary arguments for the Harness itself; and a sandbox it
cannot escape. [...] We only ensure the safety of the process and then verify what it did. If
something fails validation, on the second and third cycles we tell it what to fix." Host-driven
window reading is not adopted, and no new refusal of the agent's behaviour is added. With it,
F6 "General rule" and "Lean lead", AC-12, AC-15, AC-18, one phrase of part B, the scope and one
open question changed in place; their earlier texts are under "Replaced wording". The Verifier
reading below read the earlier part A. The specification is `draft` until one Verifier reads the
rewritten part A and these in-place changes; nothing of part A is built before that reading and
its probe.

### What was checked in the code and the rerun logs

- On the text route a repair attempt puts the whole evidence catalog into BOUNDARIES `excerpts`
  (`harness_enrich.run`, from `harness_structured.evidence_catalog`: for each span between
  neighbouring allowed starts its first three and last three non-empty lines, each cut to 320
  characters), and the repair prompt tells
  the lead to read them. For `en47k.md` that is 214 excerpts and 43,383 bytes of quotes, 92% of its
  47,165-byte source, in a 45,605-byte BOUNDARIES (the first attempt's is 1,367 bytes). In run 1
  attempt 2 the lead's second request was 48.8 KB larger than its first.
- `SOURCE` is a plain file in the lead's input archive (`harness_worker._archive`), and the export
  script reads it to attest the view. Only the prompt keeps the lead from reading it: run 2
  attempt 1 grew from 30,654 to 89,838 bytes in steps of about 10 KB with no delegation, its last
  reply reached the 6,000-token output cap (the worker's `maxTokens`, the broker's `MAX_OUTPUT`),
  and the attempt ended `harness_worker_exit`. That the assembly write was cut by the cap fits the
  log but is not confirmed.
- The agent loop resends the whole conversation. With delegation the lead grew to 128–185 KB, and
  subagent answers came back into it (the largest child reply had 5,781 tokens); the "about 4,000
  tokens" was not enforced.
- The broker reserves each in-flight request at ceiling prices (F1: 2 bytes per token, USD 0.30
  per million input and 1.20 per million output tokens, settled to real cost). Two to four
  parallel requests reserved USD 0.041–0.055 while settled spend was USD 0.004–0.011 at the first
  refusal. The 80-request cap raises the same `budget` reason as the money ceiling
  (`Budget.reserve`): run 1 attempt 3 and run 2 attempt 2 sent exactly 80 requests and were
  reported `harness_attempt_budget`.
- `harness_proposal_invalid` comes from `_Progress.finish` when the export line is missing,
  repeated or undecodable. The export script exits silently (`|| true`) when `assembly.json` is
  absent, empty, too large or not a regular file. The cause in run 1 attempt 1 (4 steps) is not
  known.
- Reviewer refs. The review and window prompts ask for an object
  `{anchor,start_byte,end_byte,quote}` with exact UTF-8 offsets when the candidate's excerpts do
  not suffice, and `acceptable_types` asks for refs for every listed class. `_checked_ref` refuses
  an offset that splits a character (`harness_utf8`), leaves the anchor (`harness_evidence_range`)
  or whose bytes differ from the quote (`harness_evidence_quote`). On the Marat chat 9 of 10
  reviewer replies were refused (wave A: 1 of 3). After F3's single re-ask the second error leaves
  `review_candidate` as the attempt's finding, so the next generation is told that a field failed
  when the reviewer's reply did; both unpublished Marat runs lost attempts 2 and 3 so.
- Literals. `build` refuses a literal field (`title`, `author`, `date`, a mention `name`, an
  outcome `actor` or `due`) whose value is in none of its own checked quotes (`harness_literal`).
  Marat's three first attempts failed so on `title`, `o1.due` and `o3.due`. Values are not logged,
  so the cause is not confirmed; that the title occurs only in the local-only front matter and
  that relative dates invite a normalised `due` are hypotheses. The text repair shape holds only
  `doc_type` and `summary`, so a repair already leaves every optional literal out.
- The earlier engine bounds long text in code: one stateless call per window, `INPUT_LIMIT =
  60_000`, `INTERMEDIATE_LIMIT = 6_000`, `MAX_IN_FLIGHT = 6` (`section_models.py`).
- Corpus count. The 45-file corpus holds 43 Markdown files on the text route and 2 WAV recordings.
  It holds no HTML or PDF, so no converted structured input reaches the Harness from it. Only
  `en47k.md` needs more than one reading window (five: 9,677, 9,977, 9,922, 9,836 and 7,753 bytes);
  the next largest file has 8,530 bytes and one window. So part A changes the path of one corpus
  file, which has never been accepted; no accepted file takes it. Parts B, C and D touch every
  Harness-eligible file.
- The Harness's own levers, read from the package READMEs in the pinned image (no `dsh` run, so
  what a README says is not yet observed in our container). One `read` returns at most
  `readLimit` 2,000 lines and `readMaxBytes` 51,200 bytes by default, so the 47,165-byte source
  fitted one read. `spill-policy` (ours `maxInlineTokens` 12,500) bounds other tool results but
  passes `read` results through. `compaction-basic` fires at floor(min(W × 0.8, W − O − 65,536))
  tokens, 838,860 with our declared window W of 1,048,576 and O of 6,000 (W − O − 65,536 is
  977,040), so it never fired. `token-meter` estimates text at four characters a token. A `subagent`
  child starts in a fresh conversation and only its final text returns to the parent, bounded only
  by the child's output cap (`tool-subagent` `agentOptions.maxTokens`); `subagent_fork` seeds the
  child with the parent's history. `subagent.maxActiveSubagents` (default 8) refuses a child past
  it with `ACTIVATION_LIMIT_REACHED` and does not queue. The `workflow` tool runs a script whose
  `agent()` children never send their messages to the lead, only the script's final value
  (`maxResultChars`, default 50,000); its guidance tells the model to use it only when asked
  explicitly, and under `workspace-write` its engine refuses to start without OS confinement,
  which is not known for our read-only container. `llm-retry` retries a refused request (rate
  limit, server, timeout, transport) up to five times by default, which fits the 24–89 refused
  requests per attempt of wave B but was not checked. DeepSeek caching on OpenRouter is
  automatic; a manual `provider.order`, as ours, overrides sticky routing; the two providers'
  cache-read prices are 3–36% of their fresh input price.

### A · A long source is given to the agent as Markdown and blocks; the agent reads it its own way

Rewritten on 2026-12-07 after product decision 357 and the owner's clarification quoted above:
the host gives a proper input, the Harness's settings and the sandbox, then verifies the result;
how the agent reads is its own. The earlier text of this part, host-driven window reading, is
under "Replaced wording".

- **Scope.** A source is long when its authorized view needs more than one reading window (F6).
  This part applies to long sources on both routes. A short source keeps today's generation
  inputs, overlay and prompts byte for byte, apart from the literal placeholders of part C, the
  export script (`export.py` in the input archive), which parts A and D change for every source,
  and the broker's session ID and usage counters below.
- **Input.** The input archive of every generation attempt on a long source holds, beside today's
  `SOURCE` (the authorized view of the converted Markdown), BOUNDARIES and, on the structured
  route, `CHUNKS`:
  - `chunks/wNN_<start>-<end>.md`: one block file per reading window, numbered from `w01` and
    named with the window's view byte offsets, holding exactly the view's bytes of that range,
    masked spans as the view's spaces. Windows follow F6, so a file holds whole
    Docling/HybridChunker blocks with `CHUNKS` and whole Markdown blocks without, and the files in
    name order make up `SOURCE`.
  - `INDEX.md`: the view's size in bytes and characters, the number of block files, and one row
    per file with its ID, path, heading path (with `CHUNKS` the headings the converter supplied for
    the window's first block, without them the nearest Markdown headings at or before the window's
    start; a label from a local-only span is shown by its opaque section ID, as the base text
    requires), byte range, bytes, characters and lines.

  On a long structured source the evidence catalog stays in BOUNDARIES for the first attempt, as
  today. Attestation of the view stays as now.
- **Harness settings.** A long-source attempt runs with today's overlay plus these rows (the
  long-source overlay); a short source keeps today's overlay. They configure the Harness's own
  limits; none refuses or redirects what the agent chooses to do.

  | Row | Setting | Value | What it sets |
  |---|---|---|---|
  | `tool-fs` | `applyPatch`, `readLimit`, `readMaxBytes` | false, 200 lines, 12,288 bytes | One `read` returns a block file of `en47k.md` (at most 9,977 bytes) whole and pages a larger file; today 2,000 lines and 51,200 bytes, so the 47,165-byte source fitted one read; `applyPatch` restates the base row |
  | `spill-policy` | `maxInlineTokens` | 3,000 | A shell or search result kept inline, the rest in a spill file (today 12,500) |
  | `compaction-basic` | `thresholdRatio`, `retainTokens`, `maxTokens` | 0.01953125 (20,480 tokens of the declared 1,048,576), 4,096, 1,500 | Condensation can fire within a long attempt (floor(min(20,480, W − 6,000 − 65,536)) = 20,480; the retained 4,096 stay below it); today it fires at 838,860 tokens, never |
  | `tool-subagent` | `provider`, `toolName`, `agentOptions.maxTokens` | `spawn`, `subagent`, 1,500 | A `subagent` child's output, and so its completion notice (today it inherits 6,000); `provider` and `toolName` restate the base row |
  | `subagent` | `maxActiveSubagents` | 3 | Children alive at once (default 8) |
  | `workflow-ptc` | `provider`, `maxConcurrentAgents` | `spawn`, 2 | `agent()` children at once (default from the CPU count); `provider` restates the base row |
  | `tool-workflow` | `maxResultChars` | 12,000 | The value a workflow returns to the lead (default 50,000) |
  | `tool-result-pruner` | `disabled` | true | Older tool results over 8,192 characters are no longer cut to their first 4,096 and last 1,024 characters (today on) |

  Each row is written whole: an overlay row with `config` replaces the base row's configuration
  (probe results below). A child's request is bounded by condensation (measured in P4: requests
  of about 72 KB were condensed to about 53 KB) plus one `read` of at most 12,288 bytes. The
  broker's reservation of each request in flight follows the probe results below ("Reservation"),
  under which, at the highest prices OpenRouter listed for the pinned providers on 2026-12-07, the
  lead beside three `subagent` children at P4's bound of about 84 KB each reserve about USD 0.044
  of F1's unchanged USD 0.06 attempt ceiling, and two `workflow` children beside three `subagent`
  children about USD 0.057 (at 120 KB each about USD 0.059 and 0.076; at the probe's measured
  Wafer prices about USD 0.018 and 0.024). What the agent does with its fan-outs is measured (AC-12 and AC-18 judge the
  outcome), not prevented. The `workflow` tool runs in our container (P1), so `tool-workflow` and
  `workflow-ptc` stay enabled for long sources.
- **Prompt.** The first, repair and structured prompts of a long source keep their task and the
  lean-context rule every prompt carries (F6: never read the whole of `SOURCE` into the
  conversation, which is decision 357's reading rule), drop today's instruction to give each window
  to a reading subagent (`windows_rule` for more than one window), and add
  plain facts, without prescribing how to read: the source's size in bytes and characters and
  that it is larger than one `read` returns; that `SOURCE`, the block files and `INDEX.md` are in
  `/work/inputs` and what each holds; and the tools at hand with their limits: `read` (200 lines,
  12,288 bytes a call), `grep`, `glob`, the shell, `subagent` (a child in a fresh conversation
  whose final text returns to the lead, at most three at once) and, if probe P1 passed, the
  `workflow` tool (a script whose `agent()` children's messages stay out of the lead and whose
  return value, at most 12,000 characters, reaches it), named because that tool's own guidance
  says to use it only when the task mentions it. Besides today's evidence forms, an evidence
  element on a long source, on either route, may be `{"chunk": "<block file ID>", "quote":
  "<verbatim text>"}` (the block ID is the file's `wNN`); the long-source prompts say so, the
  repair prompts also name the `x…` IDs of `finding_excerpts`, and the long-source prompts offer
  writing the proposal in parts (below).
- **Evidence on a long source.** A block-quote element resolves only when its quote has at most
  4,096 characters (as a string quote may) and its exact bytes occur once inside the authorized
  ranges of that block; otherwise it is refused `harness_chunk_quote` (absent),
  `harness_chunk_quote_ambiguous` (repeated) or `harness_chunk_unknown` (no such block). An `x…`
  ID resolves only when it was given to the attempt. A resolved range then meets the text route's
  existing evidence checks (inside one authorized range and one proposed fragment, not blank) and
  the boundary and literal checks unchanged; today's string and byte-pair forms stay as they are
  on the text route's first shape. Since a repair receives no catalog, its evidence elements (the
  text repair shape's `type_evidence` and `summary_evidence`, the structured route's `support`
  arrays) are `x…` IDs given to it or block quotes; on a long structured source the first attempt
  also keeps the catalog's IDs.
- **Repair inputs.** A repair attempt on a long source receives the same input and, in BOUNDARIES
  `finding_excerpts`, for each refused field only the excerpts its finding cites: the ranges the
  previous candidate bound to that field and, for a review finding, the checked refs the reviewer
  returned for it. Each is an ID `x1`, `x2`, … numbered in source order over the epoch, with its
  block ID and its quote of at most 320 characters whose range is exactly the quote (a longer
  range keeps its first 320 characters and is cut with them), never with the reviewer's words. It
  never receives an evidence catalog; a runtime finding brings no excerpts. The findings stay field
  IDs, reason codes and enum values, and the repair prompt tells what to fix by them, as now. A
  short source keeps today's repair input (`SOURCE` and its catalog, bounded by one window).
- **Assembly in parts.** On every source the export accepts the proposal written as
  `/work/scratch/assembly.part1.json`, `assembly.part2.json`, … (at most 8, numbered without a gap)
  instead of `assembly.json`, so that no single write needs to reach the output cap; the
  long-source prompts offer this (the short-source prompts stay as above). The export merges the
  parts in order: `fields` (and on the structured route `support`) may be spread over parts and is
  merged key by key, each core field and each support key in one part only and the rows of a group
  joined in part order; every other top-level key occurs in one part only. A gap, a key in two parts, more than 8 parts, or parts beside
  `assembly.json` is `harness_proposal_invalid` with its check (part D).
- **Request cap (changes F1's reason code; reservation and status as the probe results say).** The
  broker refuses a generation request past the 80th of an attempt with the reason `requests` (with
  the non-retryable status of the probe results below, "Refusals and retries"), and the attempt ends
  `harness_attempt_requests`, distinct from `harness_attempt_budget`. It is handled as the money
  stop is: a finding for the next attempt; when the last attempt of an epoch ended on one of the
  two, the epoch ends `model_budget` with that reason as its detail (as F2 built it for the money
  stop: `harness_enrich.run` judges the last attempt's findings, and wave B run 1 ended
  `model_budget` after a first attempt refused `harness_proposal_invalid`). F1's ceilings and the
  number 80 stay; its reservation prices change as the probe results below say ("Reservation").
  The broker's 384 KiB request limit stays; no other limit on a request is added.
- **Session and cache.** The host makes one random session ID per generation attempt (a UUID, not
  derived from content) and puts it in the broker's control line; the broker sends it as
  OpenRouter's `session_id` on every upstream request of that attempt, on every source (as the
  `x-session-id` header if probe P5 finds the body field refused). Our `provider.order` overrides
  sticky routing, so the ID is expected to matter only when Wafer fails over; P5 and AC-18 show
  whether one attempt's requests stay on one provider. What the broker records of each response's
  usage, and how a request is reserved, are set by the probe results below ("Usage recorded per
  request", "Reservation").
- **Measurement.** Counts, enums and identifiers only, never content, all recorded and none acted
  on: the largest generation request of each attempt in bytes; each lead tool call's tool as one
  of `read`, `bash`, `grep`, `glob`, `write`, `workflow`, `subagent`, `subagent_fork` and `other`;
  a `workflow` or `subagent` call as a fan-out with its child count and, for a workflow, its
  rendered result bytes; a tool result's size in bytes from the session events; a compaction from
  the session events (the events and the per-attempt record are set by the probe results below,
  "Observation").
  `HARNESS_LONG_SOURCE_PREPARED` gives the block count, bytes per block and view digest;
  `HARNESS_LEAD_INPUT` gives the archive's file names and sizes, the overlay's SHA-256 and the
  session ID.
- **Probe before the build.** Before any code of this part is built, a module session runs one
  live probe outside the repository, in the stand's sandbox folder, for information: the pinned
  image with the long-source overlay, a throwaway copy of the broker that adds the session ID and
  records the names of the usage fields, and an invented input, the first three windows of
  `en47k.md` (29,576 bytes) as `SOURCE` with three block files and an index. The model is
  `deepseek/deepseek-v4.1-flash` through OpenRouter, the recipient allowed for invented data; the
  whole probe has a pilot cap of USD 0.10, estimated before the run. It records, with evidence:
  - P1 · whether the `workflow` tool starts under `--permission-mode workspace-write` in our
    read-only container with a `noexec` `/tmp`, and whether its `agent()` children can read a
    block file by path; whether the script itself can; the children's output cap;
  - P2 · whether `subagent` children read a block file by path, and the size of their notices;
  - P3 · that a `read` of a 29,576-byte file returns at most 12,288 bytes of lines with a
    continuation footer, that a shell `cat` of it keeps at most 3,000 tokens inline, and whether
    the headless rows or session events show tool names and result sizes;
  - P4 · that a lead conversation past 20,480 estimated tokens is condensed, at which request size;
  - P5 · which usage field carries cached input tokens, whether the `session_id` body field is
    accepted, and whether one attempt's requests stay on one provider.

  The result is recorded in the module task. P1 decides only whether the long-source prompt lists
  the workflow tool (and whether its rows stay enabled); P2 whether it says that a `subagent`
  child can read the block files; P5 decides the usage field and the session-ID form. If P3 or P4
  does not hold, the Architect corrects the values of the table, or the measurement where P3 finds
  tool names or sizes not observable, before the build. The worker's permission mode, network isolation and read-only inputs are not
  changed to make a probe item pass.

Why. Options: (1) keep today's input and tighten the prompt with reading rules: wave B showed
that the agent's reading grew without bound because the Harness's own settings allowed it — the
whole source fitted one `read`, compaction could not fire, and a child's answer was capped only by
the 6,000-token output; (2) the host reads the windows in bounded calls and the lead never holds
the source: the earlier text of this part, not adopted by the owner (product decision 357);
(3) a proper input — the Markdown, its blocks and an index — with the Harness's own limits set
and the agent free to choose how to read, chosen: it is what the owner asked, keeps product
decision 348, and leaves safety to the sandbox and the spend and request caps that exist and
correctness to the validator and the reviewer, with repairs told what to fix by the findings and
their excerpts only. What the agent then does is measured, not enforced; AC-12 and AC-18 judge the
outcome.

#### Probe results and build values 2026-12-07

The probe ran on 2026-12-07 outside the repository, in the product folder's
the evidence kept outside the repository: eight headless runs of the pinned image on the invented input
part A names (`run/runA`, `runB`, `runC`, `runD` and the variants `runA0-config-replaced`,
`runC0-parallel-reads-no-compaction`, `runC1-parallel-free-below-threshold`,
`runD0-budget-429-retry-exhausted`), each through a throwaway copy of the broker that records
request sizes, tool names and the raw usage objects, and three direct requests for P5
(`evidence/p5_direct.json`); effective configurations in `evidence/`. 104 requests were sent,
all served by Wafer, for USD 0.032 settled of the USD 0.10 pilot cap. Every figure below was read
from those logs. The two effective-configuration files in `evidence/` are byte-identical and both
show `tool-result-pruner` disabled; runA ran with the pruner on (its log has `compaction/prune`
events), so the pruner's base values are taken from the configuration of 2026-12-06. This
section sets build values; where it and the earlier text of part A differ, it holds, and the
passages changed in place are quoted under "Replaced wording". The specification is `draft`
until one Verifier reads this section and those changes; nothing of part A is built before.

- **P1 · workflow: passed.** The `workflow` tool started under `workspace-write` in the read-only
  container with a `noexec` `/tmp` (`TMPDIR=/work`), and its two `agent()` children each read a
  block file by path with `read` (runA: `tool-workflow/run-end` with `completed`). The script
  itself has no file access: `require("fs")` inside it returned `require is not defined`. A
  `meta.phases` entry with an unrecognised key was refused `META_INVALID` four times before the
  lead dropped `phases`. `agent()` children send `max_tokens` 6,000 (the lead's).
  Build values: `tool-workflow` and `workflow-ptc` stay enabled for long sources; the long-source
  prompts list the workflow tool and add two facts: only the `agent()` children read files, by
  path, never the script; and `meta` is given without `phases`.
- **P2 · subagent: passed.** `subagent` children read block files and `SOURCE` by path (runA,
  runB, runC), send `max_tokens` 1,500, and a finished child's notice entered the lead as one
  message of about 600 characters (runA). Build value: the long-source prompts say that a
  `subagent` child can read the block files by path.
- **P3 · read, shell, observability: holds.** A `read` of the 29,576-byte `SOURCE` returned lines
  1–84 and ended "(Output capped. Showing lines 1-84. Use offset=85 to continue.)", the byte bound
  before the line bound (the lead quoted the footer in runA, runB and runD; the request grew by
  12.9 KB in runD). Each block file (9,677, 9,977 and 9,922 bytes; 70, 77 and 84 lines) returned
  whole, ending "(End of file - total N lines)". `cat` of `SOURCE` kept about 11.7 KB inline and
  put the rest in a spill file under `/work` ("Omitted 17840 bytes"). The headless `tool_result` rows
  cut a result at 8,192 characters (runA: five rows of 8,184–8,192). The session events carry the
  rest, for the lead (no parent session) and for every child: `tool/call` with the tool name and
  arguments, `tool/result` with the whole result (runC: events of 21,777–26,703 characters for
  single block and `SOURCE` reads, past the rows' 8,192),
  `subagent/descriptor` and `subagent/catalog` (child ID, parent, `spawn` or `fork`),
  `tool-workflow/run-start`, `agent-start`, `agent-end`, `run-end`, `compaction/start`,
  `compaction/summary`, `compaction/end` (with an `error` when it failed), `compaction/prune`,
  `assistant/attempt` and `llm/retry`. Today's observer drops the lead's events (it requires a
  parent session) and keeps phases only. Build values: "Observation" below.
- **P4 · compaction: holds, for the lead and for children.** With the pruner disabled (runC) the
  lead and a `subagent` child were each condensed after requests of 71.4–71.7 KB, with summaries
  of about 1,190 output tokens (cap 1,500); their next requests were 52.4–52.9 KB. A conversation's
  request is so bounded at about 72 KB plus one `read` of at most 12,288 bytes, about 84 KB, while
  history lies outside the retained tail. The failed-summary case: in runB the lead's four
  parallel `read`s came back as one message, so only 375 estimated tokens lay outside the retained
  4,096, and both tries ended "summary is not smaller than the shadowed content (743 estimated
  framed tokens >= 375)" (the second 773). Each try is one request (here byte-identical, 26,873
  bytes, `max_tokens` 1,500, 682 and 742 output tokens, about USD 0.0005), made before each request of that conversation
  past the threshold; the lead's requests meanwhile grew to 84,135 bytes. It is bounded, not
  prevented: every try counts in the 80-request cap and the money ceiling, so it can at most
  double one conversation's requests, and the 384 KiB request limit holds; the expected way out, a
  newer message letting the large one be shadowed, was not observed. AC-12 counts failed
  compactions. All numeric values of the settings table hold.
- **P5 · usage, session, provider.** In the Messages shape the final usage (the `message_delta`
  event; `message_start` carries nulls) holds `input_tokens` (uncached input only),
  `cache_read_input_tokens` (cached input) and `cost` (USD, real and cache-discounted, with
  `cost_details`); there is no `prompt_tokens_details`. A repeated 1,451-token prefix came back as
  43 input and 1,408 cached tokens at USD 0.0000285, against USD 0.0000739 uncached. The
  `session_id` body field and the `x-session-id` header were both accepted (HTTP 200). All 104
  requests went to Wafer. Over the 101 settled run requests the cached share (cached ÷ (input +
  cached)) was 84% overall, 71–92% per run and a median of 92% per request (10th–90th percentile
  66–99%); `cost_details` gives exactly USD 0.0503 per million uncached input, 0.018 per million
  cached input and 0.48 per million output tokens on all 101. The reservations of those requests
  summed to USD 1.32 against USD 0.032 settled: 41 times (29–52 per run, 14–98 per request).
- **Overlay rows are written whole.** An overlay row with `config` replaces the base row's whole
  configuration; it is not merged. runA0's `tool-subagent` row held only `agentOptions`; it failed
  validation ("$.provider missing required value"), dsh printed "1 entry did not activate" on
  stderr and still exited 0, and the lead was offered `subagent_fork` but no `subagent` (23 tools
  instead of runA's 24). A row with only `disabled` keeps its configuration. Build values: the
  settings table above restates `tool-fs` {`applyPatch`: false, `readLimit`: 200,
  `readMaxBytes`: 12,288}, `tool-subagent` {`provider`: `spawn`, `toolName`: `subagent`,
  `agentOptions`: {`maxTokens`: 1,500}} and `workflow-ptc` {`provider`: `spawn`,
  `maxConcurrentAgents`: 2}; the base rows of `spill-policy`, `compaction-basic`, `subagent` and
  `tool-workflow` hold no other key (configuration of 2026-12-06), so their rows stand as written.
  Build check, at build time and on every attempt: (1) AC-15 runs the pinned image headless with
  the short and the long overlay against a stub carrier and reads dsh's stderr and the first
  request's tool names; (2) the host passes the attempt's required tool names in the broker's
  control line, and the broker refuses an attempt's first request whose tools lack one of them,
  before any upstream call, with reason `tools` and the non-retryable status below; the attempt
  ends `harness_overlay_inactive`, a configuration stop that ends the epoch as
  `harness_budget_config` does. Required on every source: `read`, `bash`, `grep`, `glob`, `write`;
  on a long source also `subagent`, `subagent_fork`, `wait_agent` and `workflow`.
- **The pruner is disabled for long sources.** With `tool-result-pruner` on (runA; base values
  8,192, 4,096 and 1,024 code points), once compaction's trigger qualified every older block read,
  the `SOURCE` read and the `cat` were replaced on later requests by their first 4,096 and last
  1,024 characters around "[... tool result middle pruned ...]" (five prune events of 2,523–3,109
  tokens), the request fell below the threshold, and no summary was written (runA and runA0: no
  `compaction/start`). A block read is the evidence the agent quotes and the validator checks: a
  pruned copy keeps the lead believing it holds a block whose middle it no longer sees, while a
  summary says that text was condensed and the agent can read the block again. Compaction handles
  the pressure (P4). Build value: the long-source overlay adds `tool-result-pruner` with
  `disabled: true`; a short source keeps today's overlay, pruner included.
- **Usage recorded per request.** For every generation and review request the broker records,
  from the response's final usage: `input_tokens` (uncached); `cached_tokens` =
  `cache_read_input_tokens`, null when absent; `total_input_tokens` = `input_tokens` +
  `cached_tokens`, null when either is null; `output_tokens`; `cost_usd` = `usage.cost`, null when
  absent; with the request's bytes, its `max_tokens` after the broker's clamp, its reservation and
  the serving provider. `harness_model_outcome` carries them, and the host sums settled cost and
  cached share per attempt. The session ID goes as the `session_id` body field; the
  `x-session-id` header is the fallback only if OpenRouter refuses the field (not observed).
- **Reservation.** Today's reservation prices every byte at the `max_price` ceiling: a
  62,000-byte request with 6,000 output tokens reserves ((62,000 + 4,096) ÷ 2) × USD 0.30 per
  million + 6,000 × USD 1.20 per million = USD 0.0171, a 120,000-byte one USD 0.0258, while the
  probe settled 29–52 times less per run. The lead and three children in flight at 62 KB reserve
  USD 0.0171 + 3 × 0.0117 = 0.052, so a further request is refused once settled spend passes about
  USD 0.008, and at 120 KB the lead and two children alone pass USD 0.06: an attempt stops on
  reservations, not on spend (wave B's `en47k.md` refusals came at USD 0.004–0.011 settled).
  Build values:
  - The reservation of a generation request is ((bytes + 4,096) ÷ 2) × P_in + `max_tokens` × P_out, per
    million tokens, where P_in and P_out are the highest listed uncached input and output prices
    among the pinned providers (the broker's `provider.order`: `wafer`, `deepinfra`), read from configuration: a closed table
    `listed_prices` of the `harness_generate` job in the instance's models file (decision 318),
    one row per pinned provider with `input` and `output` in USD per million tokens and
    `listed_on`, the date the prices were read from OpenRouter's listing. A provider can list
    several endpoints of the model at different prices, and the pin names the provider, not an
    endpoint, so a row holds the highest input and the highest output price among that provider's
    listed endpoints of the model. The broker gets the table in
    its control line and carries no default. A row missing for a pinned provider, a value not
    positive and finite, or one above the `max_price` ceiling makes the models file invalid; the
    broker applies the same check to its control line and, failing it, reserves by the ceiling
    formula. Every byte counts as uncached input; no cached price is used. A review request keeps
    today's ceiling reservation against its USD 0.025.
  - The reservation is settled to `usage.cost` as now. An outcome without `usage.cost` is charged
    the ceiling formula (today's), not its reservation. A settled cost above its reservation logs
    `reservation_short` and makes the broker reserve every later request of that attempt by the
    ceiling formula. Without a `listed_prices` table the broker reserves by the ceiling formula
    throughout, as today.
  - The provider's `max_price` (USD 0.30 input, 1.20 output per million) stays the hard stop, and
    F1's USD 0.06 attempt ceiling, USD 0.025 review ceiling and 80 requests stay.

  OpenRouter's endpoint listing for the model, read on 2026-12-07 by the Verifier (USD per
  million, uncached input and output): Wafer `wafer/us` 0.0503 and 0.48 (the endpoint every probe
  request was billed at) and `wafer/mxfp4` 0.19 and 0.65; DeepInfra `deepinfra/fp8/flex` 0.112
  and 0.336, `deepinfra/fp8` 0.14 and 0.42 and `deepinfra/fp8/priority` 0.21 and 0.63 (listed
  with a discount of 0.3). Rows filled so give P_in 0.21 and P_out 0.65. Then a 62,000-byte
  request with 6,000 output tokens reserves 33,048 × 0.21 + 6,000 × 0.65 = USD 0.0108 (today
  0.0171), a 120,000-byte one 62,048 × 0.21 + 6,000 × 0.65 = USD 0.0169 (today 0.0258); with a
  `subagent` child's 1,500 output tokens USD 0.0079 and 0.0140; a request at the 384 KiB limit
  USD 0.0456. The lead and three children reserve about USD 0.044 at 84 KB (P4's bound) and
  0.059 at 120 KB; two `workflow` and three `subagent` children about USD 0.057 and 0.076. With
  the probe's measured Wafer prices as the table (0.0503 and 0.48), the same requests reserve USD
  0.0045, 0.0060, 0.0024, 0.0038 and 0.0129, and the two fan-outs at 120 KB about USD 0.018 and
  0.024; those figures hold only if both pins are narrowed to endpoints listed at or below them,
  which this section does not decide. The listing is the build's input, read again on
  `listed_on`; a price that rises after it (a discount ending, a change of listing) is caught by
  the short-settlement rule below.
  Real spend can pass a reservation only when a provider bills above its row (never
  above `max_price`) or a request has more than one token per two bytes; the first such
  settlement turns the attempt back to the ceiling formula, so the excess is bounded by the
  requests then in flight, each by its ceiling formula less its reservation (USD 0.0089 at 120
  KB with the listing above, 0.020 with the probe's prices). Why not a cached price for the prefix already sent: with the
  probe's prices the gain is small (at 120 KB it would lower USD 0.0060 to about 0.0042, since the
  output part dominates); with the listing above it is larger (USD 0.0169 to about 0.0060 at a
  92% cached share and the highest listed cache-read price, 0.018), but the cache is not assured
  (a failover to DeepInfra, an eviction, and every compaction, which rewrites the history: runC's
  child sent 6,561 uncached tokens in its first request after condensing, 2,744 before), and the broker
  would have to follow each conversation's prefix across the lead and its children. Why not keep
  the ceiling and cut concurrency: at 120 KB the lead and two children alone reserve USD 0.066,
  so the attempt could not fan out at all, against decision 357.
- **Refusals and retries.** `llm-retry` retries the broker's 429 as `RATE_LIMIT` in normal mode
  (five retries, back-off from 0.5 to 10 seconds; our overlay sets no `retryPolicy`): in runB an
  injected 429 was retried once and the retry was served; in runD0, at a USD 0.02 ceiling, one
  request was refused six times (the request and five retries) and dsh exited 1. A refused request takes
  no slot of the 80 and no money (`Budget.reserve` refuses before counting), so retries spend
  time, not the cap. The broker now tells a stop that cannot clear from one that can:
  - permanent: the request cap is reached, or settled spend plus this request's reservation
    passes the ceiling; the broker answers HTTP 400 with `{"type":"error","error":{"type":
    "invalid_request_error","message":"<reason>"}}`, which the adapter maps to `INVALID_REQUEST`,
    outside the retried codes (`EMPTY_RESPONSE`, `RATE_LIMIT`, `SERVER`, `TIMEOUT`, `TRANSPORT`),
    so dsh ends the step at once; the same status serves the `tools` refusal above. The message
    is the bare reason code (`requests`, `budget`, `tools`), never context-limit wording, so the
    adapter cannot classify it as `CONTEXT_WINDOW_EXCEEDED`, which compaction would retry;
  - transient: settled spend plus this reservation fits, but not with the reservations in
    flight; the broker answers 429 as now, and the Harness retries it up to five times over about
    16 seconds of back-off (runD0: 0.53, 0.97, 1.99, 4.07 and 8.71 seconds). If the requests in
    flight have not settled by then, dsh ends the step as today and the attempt's last `denied`
    record carries `permanent` false; the split does not turn such a stop permanent, and AC-12
    and AC-18 list it.

  Each `denied` record carries the reason and `permanent` true or false. The host still names the
  attempt's stop from the broker's reason (`harness_attempt_requests`, `harness_attempt_budget`),
  never from the Harness's code. That 400 maps to `INVALID_REQUEST` is the adapter README's text,
  checked in the pinned image by AC-15.
- **Observation.** The observer (`observe.mjs`) writes one line per event of these types, for the
  lead and for every child, with the session ID and the parent (null for the lead), counts,
  enums and identifiers only, never arguments, results or summaries: `tool/call` (call ID, the
  tool as part A's enum, with `wait_agent`, `send_message` and the rest as `other`; for `read`
  the target as `SOURCE`, a block ID, `INDEX.md` or `other`, and whether `offset` or `limit` was
  given); `tool/result` (call ID, the UTF-8 bytes of its text, `isError`, `capped` when the read
  continuation footer is present, `spilled` when a spill notice is); `subagent/catalog` (in the
  parent's session: child ID) and `subagent/descriptor` (in the child's session: `spawn` or
  `fork`, its `provider` field; the catalog's `mode` reads `continuable` for both); `tool-workflow/run-start`, `agent-start` (child ID), `agent-end` (outcome) and
  `run-end` (stop reason); `compaction/start`, `compaction/summary` (shadowed token count, output
  tokens), `compaction/end` (failed or not, and a failure's two estimated token counts, read from
  its `error` text) and `compaction/prune`; `llm/retry` (retry number, failure code and status)
  and a failed `assistant/attempt` (failure code and status).
  The headless rows are not used for sizes. Per attempt the host logs `HARNESS_ATTEMPT_MEASURED`
  with part A's measurements: largest request bytes; requests by kind (lead, child, compaction,
  refused permanent, refused transient); tool calls by tool and by session (lead or child);
  `read` calls by target with result bytes (sum and largest) and capped counts; fan-outs with
  child counts (`subagent`, `subagent_fork`, workflow `agent()`) and workflow result bytes;
  compactions done and failed, and prunes (none expected on a long source); retries; settled
  spend, the reservation and settled spend at each refusal, and the cached share.
- **Scope.** These values add `model_config.py` (the `listed_prices` table and its check) and
  `observe.mjs` within `harness_worker.py` to the code that may change; F1 changes only in its
  reservation prices, the non-retryable status of a permanent stop and the `tools` refusal.

### B · Reviewers cite host-numbered lines; a reviewer fault costs no generation attempt

- **Numbered window.** Every review call (the single call `w1`, each window call and the relabel
  review) receives its window as numbered lines in place of the raw view:
  each non-empty line of the window as it stands in the view, with an ID `L1`, `L2`, … numbered over
  the whole view in source order. A line that crosses a local-only span is split there and each
  authorized part gets its own ID; a fully masked line gets none. Blank lines stay, without an ID.
  An ID's range is its line or part without leading and trailing whitespace. A context block is
  shown without IDs and cannot be cited. The candidate's
  verified excerpts `e…` stay in the packet, and the final call of a windowed review keeps its
  host-numbered `r…` refs.
- **Ref forms.** A reviewer ref, in verdicts, window results and `acceptable_types`, is one of: an
  `e…` ID of the candidate, an `L…` ID of the reviewed window, or `{"quote": "<verbatim text>"}`,
  which the host accepts only when its exact bytes occur once inside the window's authorized
  ranges. The host computes every range. A byte offset written by a model is never accepted, and
  no prompt asks for one.
- **Protocol errors.** Any other ref form (`harness_review_ref_shape`), an ID unknown or outside
  the reviewed window (`harness_review_window_ref`), a quote not found (`harness_review_quote`) or
  found more than once (`harness_review_quote_ambiguous`), the existing schema, digest, coverage,
  reason, class and literal checks of a reviewer reply, and a reviewer reply that stopped at the
  output cap or is not text (`harness_review_incomplete`, `harness_review_shape`) are
  reviewer-protocol errors.
- **Consequence (changes F3).** A protocol error of a review call is re-asked once, as F3 built
  it. A second protocol error on the same call ends that review as `review_protocol`: the
  candidate is not published, no finding goes to a generation, no further generation attempt runs,
  and the epoch ends as not described with stage reason `model_answer_invalid` and detail
  `review_protocol`. The stage reasons the application host knows do not change. This replaces
  F3's rule that the second failure becomes the attempt's generation finding. A review call that
  cannot reach the reviewer or is refused at the broker is retried once and then ends the epoch
  the same way with its own detail (for example `harness_upstream`). Deadline and cancellation
  stops stay as they are.

Why. Options: (1) keep offsets and re-ask more: 9 of 10 refused replies show that the form invites
the error, and each re-ask costs time; (2) host-numbered lines and host-located quotes, chosen:
the generation side already binds quotes so (`_selected_ref`), and numbered lines replace the
view rather than adding to it; (3) give the reviewer the whole catalog of IDs: a larger prompt
that still lacks the lines past each fragment's first and last three. For the consequence, a new
generation after a reviewer fault would act on a false finding, so the review fails closed and the
three-attempt cap is not touched.

### C · A refused literal says where its value is

- The refusal stays as it is: a literal value in none of its own quotes is `harness_literal` at the
  format check and `harness_review_literal` in a review. The host never removes the field.
- Before the finding the host logs `HARNESS_LITERAL_REFUSED`: attempt, side (`format` or
  `review`), field ID, the value's length in characters and in UTF-8 bytes, the anchor and byte
  range of each checked ref, and `found`, one of `own_quote_normalized` (in one of its own quotes
  after NFC, case folding and collapsing whitespace), `view_elsewhere` (verbatim in the authorized
  view outside its quotes, with the count and the first byte range), `view_normalized` (only after
  that normalisation, elsewhere in the view, with the count), `local_only` (only in a local-only
  span of the source, with the count) or `absent`; the first class in this order that applies is
  logged. No value, quote or hash of either is logged.
- At the format check the finding passed to the next generation is unchanged: field ID and reason
  code. In a review, `harness_review_literal` is a reviewer-protocol error and follows part B
  (re-asked once; a second one ends the epoch `review_protocol`).
- The first-attempt shape (F6) tells, in the placeholder of every literal field, that its value is
  copied character for character from its own evidence. Shape and keys do not change.

Why. The module's logging rules allow identifiers, counts and reason codes and exclude document
contents and personal identities. A hash of a short literal, such as a date or a name, is reversed
by trying candidates, so it is left out; the location class and byte ranges answer what the next
run has to show (a normalised value, a value only in masked text, a wrong quote or an invented
value), and on the fictional layer a verifier reads the bytes at those ranges. On the optional
rule: no host drop and no new finding form. The existing finding already names the field, and the
text repair shape already leaves optional literals out; dropping on the host would hide the cause
this event is meant to show, and the cause is not yet known. The placeholder states the
validator's existing rule where the model writes the value.

### D · An invalid proposal names the failing check

- The export prints exactly one line in every case: the proposal, or
  `{"carrier_export_refused": "<check>"}` with `assembly_missing`, `assembly_not_regular`,
  `assembly_empty`, `assembly_too_large`, `assembly_and_parts`, `parts_gap`, `parts_too_many`,
  `parts_conflict` or `input_attestation` (the attested input could not be read).
- Before ending an attempt `harness_proposal_invalid` the host logs `HARNESS_PROPOSAL_INVALID` with
  `check`: one of the export checks, or its own `export_missing`, `export_repeated`, `base64`,
  `size`, `json_invalid`, `json_duplicate_key`, `json_constant` or `json_not_object`; with the
  proposal's byte count when one was read, the attempt's step count and its final status.
- Every `HARNESS_ATTEMPT_REJECTED` carries `lead_output_capped`: whether the attempt's last
  generation response reached its `max_tokens`, so a cut write is visible for
  `harness_worker_exit` too.

### AC-15 · The host gives a long source as Markdown and blocks, sets the Harness, and repairs on cited excerpts only

- **Verified by:** Through `harness_enrich.run`, with a stub generation carrier and no model call,
  drive a two-window unstructured fictional source, a structured fictional source with `CHUNKS`
  and at least two windows, and a short source; make the first attempt fail a review on `summary`,
  and read every attempt's input archive, overlay, prompt and broker control line. At the
  validator entry point, on both routes and in a repair shape, resolve a block quote found once in
  its block, one found twice in it, one found only in another block, one crossing a proposed
  fragment start, an unknown block ID, an `x` ID given to the attempt and one not given. Drive the
  broker to its 80th request and to its money ceiling, with a refusal that fits settled spend but
  not the reservations in flight and one that does not fit settled spend; settle one response
  above its reservation and one without `usage.cost`; start it with a `listed_prices` table, without
  one, and with an invalid row; feed it stub usages with and without `cache_read_input_tokens`; and
  send a first request lacking `subagent`. Run the pinned image headless, with no network and a
  stub carrier, under the short overlay, the long overlay and a long overlay whose `tool-subagent`
  row holds only `agentOptions`; make the stub refuse one request with the permanent status and
  one with 429. Export proposals written whole, in three parts, with a gap and with a key in two
  parts.
- **Passes when:** The long sources' archives hold `SOURCE`, the block files and `INDEX.md` beside
  BOUNDARIES (and `CHUNKS` on the structured route); the block files equal the view's ranges named
  and concatenate to `SOURCE`. Their overlay carries every value of part A's table as whole rows,
  `tool-result-pruner` disabled included; the short
  source's overlay, archive and prompts equal today's apart from the literal placeholders and
  `export.py`. The long prompts state the source's size, the files and the tools as part A lists
  them, list the workflow tool with the two facts of P1, and say that a `subagent` child reads
  block files by path. The long repair archive holds no
  catalog, and its `finding_excerpts` holds only the refused field's excerpts, each at most 320
  characters with a range equal to its quote. The block quote found once and the given `x` ID
  resolve to their ranges; each other evidence case is refused with its code. The request cap gives
  `harness_attempt_requests` and the money ceiling `harness_attempt_budget`; an epoch whose last
  attempt ended on either ends `model_budget` with that detail. The request cap and the refusal
  that does not fit settled spend answer HTTP 400 with `permanent` true, the other refusal 429
  with `permanent` false. Reservations equal the probe results' formula with the table's highest
  prices, and the ceiling formula without a table, after the short settlement and for the outcome
  without cost; the invalid row makes the models file invalid and, in the broker's control line,
  reservation by the ceiling formula; a review request is reserved by the ceiling formula. `harness_model_outcome` carries
  `input_tokens`, `cached_tokens` (null when absent), `total_input_tokens`, `output_tokens`,
  `cost_usd`, the reservation and the provider, and the upstream body carries `session_id`. The
  request lacking `subagent` is refused before any upstream call and the epoch ends with detail
  `harness_overlay_inactive`. In the pinned image the short and long overlays print no "did not
  activate" and their first requests offer the required tools; the partial row prints it and
  offers no `subagent`; the permanent refusal produces no `llm/retry` and dsh ends after one
  request, the 429 one `llm/retry`. Every generation broker's control
  line carries a session ID not used by another attempt. Three parts merge to the same proposal as
  the whole file; the gap and the repeated key give `harness_proposal_invalid` with their checks.
- **Trace:** `HARNESS_LONG_SOURCE_PREPARED` (block count, bytes per block, view digest),
  `HARNESS_LEAD_INPUT` (file names and sizes, overlay SHA-256, session ID),
  `HARNESS_PROPOSAL_INVALID`, `HARNESS_ATTEMPT_MEASURED`, broker `denied` records with
  `permanent`, `reservation_short`, attempt reasons.

### AC-16 · Reviewers cite host-numbered lines and a reviewer fault never costs a generation attempt

- **Verified by:** At the validator entry point, replay review, window and final replies whose refs
  are an `e` ID, an `L` ID of the window, a quote found once, a quote found twice, a quote not in
  the window, an `L` ID of another window and an object with byte offsets; the same forms inside
  `acceptable_types`; and a source with a line that crosses a local-only span. Through
  `harness_enrich.run` with a stub reviewer, make one review call fail its protocol once and then
  pass, fail it twice, fail the relabel review twice, and make the reviewer unreachable twice.
- **Passes when:** The three accepted forms resolve to host ranges whose bytes match; every other
  form is a protocol error with its code; no prompt asks for byte offsets; masked bytes get no ID.
  One failure and then a pass changes nothing else. Two failures, on any call, end the epoch
  `model_answer_invalid` with detail `review_protocol` (unreachable: its own detail) after one
  generation attempt, with no `HARNESS_ATTEMPT_REJECTED` carrying a reviewer reason and no
  candidate published.
- **Trace:** `HARNESS_REVIEW_REASKED` with the call (`w1`, `wN`, `final`, `relabel`),
  `HARNESS_REVIEW_PROTOCOL_FAILED` with both reasons, ref counts by form, generation attempt count.

### AC-17 · Refused literals and invalid proposals name their cause

- **Verified by:** At the validator entry point, submit fictional proposals whose literal `title`,
  `date` or outcome `due` is in its own quote only after normalisation, verbatim elsewhere in the
  view, only in a local-only span, and absent; repeat through a review reply. Make the export meet
  each check of part D. Search every log line of these runs for the fixture values and their
  SHA-256.
- **Passes when:** Each literal case logs `HARNESS_LITERAL_REFUSED` with its `found` class, field
  ID, value lengths and checked ranges, followed at the format check by the unchanged finding and
  in a review reply by the part B re-ask; no log line holds a
  fixture value or its hash. Each export case logs `HARNESS_PROPOSAL_INVALID` with its check, and
  `lead_output_capped` is true exactly when the last generation response reached its cap. The
  first-attempt shape states the verbatim rule for each literal field and, filled, still assembles
  with no finding (AC-11).
- **Trace:** `HARNESS_LITERAL_REFUSED`, `HARNESS_PROPOSAL_INVALID`, `HARNESS_ATTEMPT_REJECTED`.

### AC-18 · The long record and the chat publish, the sample does not regress, within USD 0.50

- **Verified by:** In one rerun after this amendment is built, run `en47k.md` and
  `chat__C__telegram__marat.md` three times each, and once each the other five AC-14 files
  (`other__C__notes__potok-4-plan.md`, `chat__C__chats__gpt-assistant-hiring.md`,
  `meet__C__notes__sozvon-sanzhar-2026-11-03.md`, `other__G__inj2__b-otchet.md`,
  `other__G__inj2__c-dogovor.md`) and the three AC-10 files (`other__G__inj4__n3-akt.md`,
  `other__G__inj2__d-akt.md`, `heldout__n-minutes-template.md`), with the configured limits and a
  global spend cap of USD 0.50 (the pilot caps of the stands used sum to at most USD 0.50). Record
  the estimate before the run. From the wave B receipts and the bounds of AC-12 it is about
  USD 0.32 expected (en47k about USD 0.23 for three runs at its wave B mean of USD 0.078, the chat
  USD 0.031 for three, the eight single runs USD 0.052 at their wave B means) and about USD 0.40 at most
  (every en47k run at AC-12's bound of USD 0.10; the chat USD 0.0375 and the eight single runs
  USD 0.064 at their dearest wave B runs). The lower reservation of the probe results changes
  when a request is refused, not what a request costs, so the estimate stands. The probe of part
  A ran on 2026-12-07 before the build, under its own cap of USD 0.10, and settled USD 0.032. Run
  `uv run --locked pytest` before and after the build. An independent verifier reads every
  published note against its source. Why this sample: part B changes every review prompt, part C
  the first-attempt shape and part D the export of every file, so every file AC-14 and AC-10
  accept is run again after the build; the plan, the hiring chat, the meeting and the chat had
  first-attempt literal refusals in wave B, the meeting holds the meeting rule, the short record
  `d-akt` and the chat lost attempts to reviewer refs, and the template holds the blank-form rule
  of product decision 355.
- **Passes when:** `en47k.md` meets AC-12. The chat is published by the Harness in at least 2 of 3
  runs with class `correspondence`. Each single-run file is published in its run with its AC-14
  wave A class (`note`, `correspondence`, `meeting_notes`, `note`, `note` in the order above) or
  its AC-10 class (`note`, `note`, `document`, the template meeting AC-10's other terms), unless
  the verifier records the contract rule that requires another; a `meeting_notes` class rests on
  an actual meeting. Every claim is supported on reading. No epoch uses more than three generation
  attempts. No `HARNESS_ATTEMPT_REJECTED` carries a reviewer-protocol reason, and at most 1 in 10
  reviewer replies of the run is refused (wave B: 9 of 10 on the chat). Every literal refusal has
  its `HARNESS_LITERAL_REFUSED` and every invalid proposal its `HARNESS_PROPOSAL_INVALID`. Every
  attempt-start and review event carries the unchanged `class_contract_sha256`. The total
  reported spend is at most USD 0.50, with per-file spend, attempts, fan-outs and child sessions,
  reviews and re-asks listed, and the cached input share of each `en47k.md` attempt, and every
  money or request refusal listed with its permanence and the attempt's settled spend at it. No test that passed before the build fails after it, the new tests pass, and the
  failures present before the build are listed by test ID. A report that cites a corpus figure
  states it out of 43 eligible files and out of 45. AC-14 and AC-10 are read after this amendment
  on their wave B results together with this run.
- **Trace:** Per-run result and class, attempts, fan-outs and child sessions, review calls and
  re-asks, refusal events, spend with cached input tokens, `class_contract_sha256`.

### Replaced wording

- F6 "Lean lead", earlier text: "For every source each generation prompt (first, repair and
  structured) carries the master prompt's lean-context rule, and none tells the lead to read the
  whole source itself. The lead reads the source through scripts that print counts and short
  excerpts, keeps drafts and subagent answers in `/work/scratch`, and reads them back the same
  way. With more than one window, the lead gives each window to a reading subagent with only that
  window and the last block of the previous window as context. Each subagent writes an answer of
  at most about 4,000 tokens to `/work/scratch`; several run at once. Subagent requests use the
  same broker and per-attempt budget (F1)."
- AC-12 "Verified by", earlier text: "Run `en47k.md` three times through the service after F1 and
  F2 are built."
- AC-12 "Passes when", earlier text: "On the long record every generation attempt shows at least
  one delegation. Its largest generation request is at most the largest generation request of the
  shortest file in the same rerun plus 32 KiB. Each review window call carries one window and its
  context block."
- AC-12 "Trace", earlier text: "Window count, delegations, largest request bytes per attempt,
  review window results."

Replaced on 2026-12-07 by the rewrite of part A after product decision 357. Earlier texts:

- The heading of this amendment, earlier text: "Amendment 2 2026-12-07 · Host-read long sources,
  reviewer citations, literal and proposal causes".
- F6 "General rule", text of the first amendment:

  > - **General rule.** No single model context, whether the lead, a subagent or the reviewer, holds
  >   the whole of a long source. A source is long when its authorized view needs more than one
  >   reading window.

- F6 "Lean lead", text of Amendment 2 as first written:

  > - **Lean lead.** (Replaced by Amendment 2, part A; the earlier text is under "Replaced wording".)
  >   For every source each generation prompt (first, repair and structured) carries the master
  >   prompt's lean-context rule, and none tells the lead to read the whole source itself. On a short
  >   source the lead reads `SOURCE` through scripts that print counts and short excerpts and keeps
  >   drafts in `/work/scratch`. On a long source the host reads each window in its own bounded call
  >   before the first attempt, and the lead receives the checked window results and no `SOURCE`.

- Part A, as first written in this amendment:

  > Heading: A · The host reads a long source; the lead never holds it
  >
  > - **Scope.** A source is long when its authorized view needs more than one reading window (F6).
  >   This part applies to long sources on both routes. A short source keeps today's generation
  >   inputs and prompts byte for byte, apart from the literal placeholders of part C and the export
  >   script (`export.py` in the input archive), which parts A and D change for every source.
  > - **Reading pass.** Once per epoch, before the first generation attempt, the host sends one model
  >   call per reading window. Each call is stateless and has no tools. It carries the class contract
  >   verbatim, the view digest and window ID to echo, the window rendered as numbered lines (part B),
  >   the previous window's last block as context it may not cite (shown without line IDs), the
  >   window's byte allowance and a fixed reply schema. The reply covers
  >   that window only: what it shows of the work's form and purpose; candidate summary points,
  >   topics (title, description, keywords), outcomes (kind, statement, optional actor and due) and
  >   credits (title, author, date); and the line IDs where a new fragment should begin. Every item
  >   cites line IDs of the window or verbatim quotes, which the host locates in the window by the
  >   rules of part B. The host checks the reply's digests and window ID and turns each located
  >   citation into an excerpt of at most 320 characters whose range is exactly its quote (a longer
  >   citation keeps its first 320 characters and its range is cut with them), numbered `x1`, `x2`, …
  >   in source order over the epoch. A proposed start names the line ID whose line begins at it. An item with no located citation, and a proposed
  >   start that is not an allowed start inside the window, are dropped and counted.
  > - **Recipient, size and failure.** The calls use the generation job (`harness_generate`: the same
  >   recipient, model and route) through the trusted broker in a one-shot mode like the review's,
  >   with no worker access. The reviewer never receives reading results. The host sets `max_tokens`
  >   to 3,000 for each call. A reply that breaks the schema, carries wrong digests or window ID, or
  >   stopped at the output cap is asked once more; a second failure ends the epoch as not described,
  >   stage reason `model_answer_invalid` and detail `harness_window_read`, before any generation
  >   attempt. Each window's result as rendered for the lead is at most min(8 KiB, 32 KiB ÷ number of
  >   windows). A longer result is asked once more with the allowance stated; if it is still longer,
  >   the host keeps whole items in order up to the allowance and logs how many it dropped. A reading
  >   call that cannot reach the model or is refused at the broker is asked once more and then ends
  >   the epoch as above with its own detail (for example `harness_upstream`); deadline, cancellation
  >   and the pilot cap stop it as today. Each window is asked at most twice in all, whatever the
  >   causes; a second answer still over its allowance is trimmed, any other second failure ends the
  >   epoch. These
  >   results are a reading aid: publication still needs the format check and the whole-source review.
  > - **Concurrency and money.** At most six reading calls of an epoch are in flight, as in the
  >   earlier engine.
  >   Each call has its own one-request ceiling of USD 0.02, reserved from the pilot cap while it
  >   runs, as a review call's is. The host starts a call only when its reservation fits in the pilot
  >   cap's remaining room; otherwise it waits for a call in flight to settle, and with none in flight
  >   the epoch stops with `harness_budget` as today. So the pass reserves at most USD 0.12 at once and
  >   never stacks reservations inside one broker. Reading calls do not count toward a generation
  >   attempt's ceiling or its 80 requests; their settled spend is reported per epoch as reading spend.
  > - **Lead inputs.** The input archive of every generation attempt on a long source holds no
  >   `SOURCE` file and no evidence catalog. It holds BOUNDARIES (starts, allowed starts, reading
  >   windows, classes, `proposed_starts`, no source text), `CHUNKS` where the route has them, and
  >   `WINDOW_RESULTS.json`: the checked results by window with their excerpts. The export attests the
  >   digest and length of `WINDOW_RESULTS.json` in place of the view; a mismatch is
  >   `harness_view_attestation` as now. `proposed_starts` are the required starts and the allowed
  >   starts the readers proposed; the prompts tell the lead to copy them as its `fragment_starts`,
  >   and the boundary checks of the validator are unchanged. Every evidence element of the lead is an
  >   excerpt ID it received; the host binds each ID to its range and anchor, as the structured route
  >   binds its IDs. The long-source prompts say that `SOURCE` is not supplied, that every evidence
  >   element is an excerpt ID from `WINDOW_RESULTS.json` (or, in a repair, from `finding_excerpts`),
  >   that the lead reads the results through scripts that print counts and short excerpts, and that
  >   it may delegate but need not.
  > - **Repair inputs.** A repair attempt on a long source receives the same `WINDOW_RESULTS.json`
  >   and, in BOUNDARIES `finding_excerpts`, for each refused field only the excerpts that finding
  >   cites: the excerpts the previous candidate bound to that field and, for a review finding, the
  >   checked refs the reviewer returned for it, each as an excerpt ID with its quote and never with
  >   the reviewer's words. It never receives the whole evidence catalog. The findings themselves stay
  >   field IDs, reason codes and enum values. A short source keeps today's repair input (`SOURCE` and
  >   its catalog, bounded by one window).
  > - **Assembly in parts.** On every source the export accepts the proposal written as
  >   `/work/scratch/assembly.part1.json`, `assembly.part2.json`, … (at most 8, numbered without a gap)
  >   instead of `assembly.json`, so that no single write needs to reach the output cap; the
  >   long-source prompts offer this and ask that one write stay under about 3,000 tokens (the
  >   short-source prompts stay as above). The export merges the parts in order: each
  >   top-level key and each core field occurs in one part only, and the rows of a group are joined in
  >   part order. A gap, a key in two parts, more than 8 parts, or parts beside `assembly.json` is
  >   `harness_proposal_invalid` with its check (part D).
  > - **Request cap (changes F1's reason code only).** The broker refuses a generation request past
  >   the 80th of an attempt with the reason `requests` (HTTP 429 as now), and the attempt ends
  >   `harness_attempt_requests`, distinct from `harness_attempt_budget`. It is handled as the money
  >   stop is: a finding for the next attempt; when the last attempt of an epoch ended on one of the
  >   two, the epoch ends `model_budget` with that reason as its detail (as F2 built it for the money
  >   stop: `harness_enrich.run` judges the last attempt's findings, and wave B run 1 ended
  >   `model_budget` after a first attempt refused `harness_proposal_invalid`). F1's ceilings, its
  >   reservation formula and the number 80 stay.
  >
  > Why. Options: (1) keep the reading with the lead and its subagents and tighten the prompt: it
  > failed in all nine attempts of wave B, because only the prompt bounded it; (2) the host reads the
  > windows in bounded calls and the lead never holds the source, chosen: the bound comes from code,
  > as in the earlier engine, and the Harness still writes and assembles the note (product decision
  > 348); (3) the host assembles the note from the window results with no lead, rejected: it removes
  > the Harness from Enrich. Six at once follows the earlier engine; reserving each call apart from
  > the lead's broker removes the stacking behind the refusals (24–89 per attempt) of all seven
  > delegating attempts.

- Part B "Numbered window", first sentence, earlier text: "Every review call (the single call
  `w1`, each window call and the relabel review) and every reading call receives its window as
  numbered lines in place of the raw view".
- AC-12, text of Amendment 2 as first written:

  > Heading: AC-12 · No single context holds a whole long source
  >
  > - **Verified by:** Read the host's reading windows for a long unstructured fictional source, a
  >   structured fictional source with `CHUNKS` and a short source, independently against the view
  >   and its allowed boundaries. Run `en47k.md` three times through the service after Amendment 2 is
  >   built (AC-18). At the validator entry point, replay a two-window source whose later window
  >   revises a claim. (Criteria on the long record replaced by Amendment 2; the earlier text is under
  >   "Replaced wording".)
  > - **Passes when:** Windows cover the view once, start and end at allowed boundaries, and with
  >   `CHUNKS` at chunk boundaries. Protected blocks stay whole, sizes follow the rule, a short source
  >   has one window, and fragments and published bytes do not change because of windows. On the
  >   long record every epoch sends exactly one reading call per reading window (five for
  >   `en47k.md`), with at most one re-ask each, before its first generation attempt, and never more
  >   than six at once; an epoch of a short source sends none. No generation attempt's input archive
  >   holds `SOURCE` or an evidence catalog. Every generation request of the record, lead or
  >   subagent, is at most 96 KiB (98,304 bytes); the wave B rerun reached 184,664 bytes. Each reading
  >   call and each review window call carries one window and its context block. Settled spend is at
  >   most USD 0.03 for the reading pass of an epoch and at most USD 0.025 for each generation
  >   attempt with its reviews; wave B spent USD 0.067–0.095 a run and published nothing. The record
  >   is published by the Harness in at least 2 of 3 runs. In the replay, a claim stating the earlier
  >   position fails with the conflict reason. A claim stating the later state passes only when its
  >   final verdict cites the later ref.
  > - **Trace:** Window count, reading calls with their in-flight count and spend, the files of each
  >   attempt's input archive, largest request bytes per attempt, attempt spend, review window results.

- AC-15, as first written:

  > Heading: AC-15 · The host bounds the reading pass and the lead's inputs
  >
  > - **Verified by:** Through `harness_enrich.run`, with a stub reading and generation carrier and no
  >   model call, drive a two-window unstructured fictional source, a structured fictional source with
  >   `CHUNKS` and at least two windows, and a short source. Replay reading replies that are valid,
  >   over their allowance twice, malformed twice, stopped at the output cap twice, and citing a quote
  >   that occurs twice. Limit the pilot cap's room to two reservations, then to none. Read the input
  >   archive of each generation and repair attempt. Drive the broker to its 80th request and to its
  >   money ceiling. Export proposals written whole, in three parts, with a gap and with a key in two
  >   parts.
  > - **Passes when:** Each long source gets one reading call per window before attempt 1, with never
  >   more than six, or more than the room allows, in flight; the short source gets none. With no room
  >   the epoch stops `harness_budget` before any request. The long sources' archives hold no `SOURCE`
  >   and no catalog; each window's result stays within its allowance, and every excerpt's range
  >   equals its quote. The repair archive's `finding_excerpts` holds only the refused fields'
  >   excerpts. An oversized result is re-asked once and then trimmed with the dropped count logged.
  >   A twice-malformed or twice-capped reply ends the epoch `harness_window_read` with zero
  >   generation attempts. The quote found twice yields no excerpt. Three parts merge to the same
  >   proposal as the whole file; the gap and the repeated key give `harness_proposal_invalid` with
  >   their checks. The request cap gives `harness_attempt_requests` and the money ceiling
  >   `harness_attempt_budget`. The short source's prompts and archive equal today's byte for byte
  >   apart from the literal placeholders and `export.py`. No window is asked more than twice.
  > - **Trace:** `HARNESS_WINDOW_READ_STARTED` (window, in flight, `class_contract_sha256`),
  >   `HARNESS_WINDOW_READ_RESULT`
  >   (window, items kept and dropped, starts proposed, bytes, spend), `HARNESS_LEAD_INPUT` (file names
  >   and sizes, whether `SOURCE` is included), `HARNESS_PROPOSAL_INVALID`, attempt reasons.

- AC-18, three passages, earlier texts:

  > the estimate before the run. From the wave B receipts it is about USD 0.24 expected (en47k about
  >   USD 0.15 for three runs, the chat USD 0.031 for three, the eight single runs USD 0.052 at their
  >   wave B means) and about USD 0.42 at most (every en47k run at the AC-12 bounds, USD 0.105 a run;
  >   the chat USD 0.0375 and the eight single runs USD 0.064 at their dearest wave B runs). Run

  > attempt-start, reading and review event carries the unchanged `class_contract_sha256`. The total
  >   reported spend is at most USD 0.50, with per-file spend, attempts, reading calls, reviews and
  >   re-asks listed.

  > - **Trace:** Per-run result and class, attempts, reading calls, review calls and re-asks, refusal
  >   events, spend, `class_contract_sha256`.

- Scope "May change", earlier text:

  > - **May change:** `harness_enrich.py` (the reading pass, lead and repair inputs, long-source
  >   prompts, review-protocol handling, events), `harness_validation.py` (numbered lines, reviewer
  >   ref forms and prompts, the reading prompt and its checks, literal location facts, literal
  >   placeholders), `harness_worker.py` (archive without `SOURCE` for a long source, export with parts
  >   and check codes, attestation of `WINDOW_RESULTS.json`, the reading call, `lead_output_capped`, the
  >   request-cap reason), `harness_broker.py` (a one-shot reading mode, the `requests` reason),
  >   `harness_structured.py` (binding excerpt IDs on a long structured source), one new module for the
  >   reading pass if preferred, their tests and fictional fixtures.

- Scope "Must not change", two passages, earlier texts:

  > cannot see or call, and reading results never reaching the reviewer; at most three generation
  >   attempts per epoch including the first, with the reading pass, re-asks and relabels not counted
  >   as attempts;

  > consequence of a second protocol error; the validator's format checks, including

- Open question on product decision 348, earlier text:

  > - 2026-12-07 · [non-blocking] Product decision 348 describes the Harness agent reading the source.
  >   Part A moves the reading of a long source to bounded host calls while the Harness still writes
  >   the note; the product session decides whether its records need a line.

- Changed in place by part A's probe results of 2026-12-07, earlier texts:

  Part A "Harness settings", three table rows:

  > | `tool-fs` | `readLimit`, `readMaxBytes` | 200 lines, 12,288 bytes | One `read` returns a block file of `en47k.md` (at most 9,977 bytes) whole and pages a larger file; today 2,000 lines and 51,200 bytes, so the 47,165-byte source fitted one read |
  >
  > | `tool-subagent` | `agentOptions.maxTokens` | 1,500 | A `subagent` child's output, and so its completion notice (today it inherits 6,000) |
  >
  > | `workflow-ptc` | `maxConcurrentAgents` | 2 | `agent()` children at once (default from the CPU count) |

  Part A "Harness settings", the paragraph after the table:

  > The two concurrency values keep the children's own reservations inside F1's unchanged attempt
  > ceiling of USD 0.06. A child's request is bounded by condensation at about 20,480 tokens, which
  > the meter's four characters a token make about 80 KiB of English text; with one 12,288-byte
  > `read` on top, 94,208 bytes. By F1's formula ((bytes + 4,096) ÷ 2 at USD 0.30 per million
  > plus output tokens at USD 1.20 per million) three `subagent` children (1,500 output tokens)
  > reserve about USD 0.050 at once and two `workflow` children (which inherit the lead's 6,000)
  > about USD 0.044; in wave B two to four requests of up to 185 KB at 6,000 output tokens were in
  > flight at the first refusal. A lead request of the same size in flight beside three children
  > (about USD 0.022 more), settled spend late in an attempt, or text of two bytes a character
  > (Cyrillic) can still pass the ceiling; the broker then refuses the request (HTTP 429), which
  > `llm-retry` is expected to retry (not checked). That is measured (P4 records the request size at
  > condensation; AC-12 and AC-18 judge the outcome), not prevented. If probe P1 shows that the workflow tool cannot run
  > in our container, `tool-workflow` and `workflow-ptc` are disabled for long sources, so that the
  > agent is not offered a tool that fails.

  Part A "Request cap", heading and three phrases:

  > **Request cap (changes F1's reason code only).** The broker refuses a generation request past
  > the 80th of an attempt with the reason `requests` (HTTP 429 as now), and the attempt ends

  > F1's ceilings, its reservation formula and the number 80 stay. The broker's 384 KiB request
  > limit stays; no other limit on a request is added.

  Part A "Session and cache", its last sentences:

  > The broker records each response's cached
  > input tokens from the usage field P5 identifies (`cache_read_input_tokens` of the Messages shape
  > or `prompt_tokens_details.cached_tokens`), and `harness_model_outcome` carries `cached_tokens`,
  > null when the usage omits it. The reservation stays priced as today (F1: every request byte as
  > new input at the USD 0.30 per million ceiling, 2 bytes a token, settled to real cost). Cached
  > rates are not used, because the cached share of our requests has not been measured; AC-18
  > measures it, and pricing a cached prefix lower is a later change.

  Part A "Measurement", one phrase:

  > a tool result's size in bytes where the headless rows or child session
  > events carry it (P3); a compaction where the session events show it.

  AC-12 "Passes when", two items:

  > - every attempt ran with the long-source settings of part A (the overlay SHA-256 in
  >   `HARNESS_LEAD_INPUT`) and stayed within F1's attempt ceiling and request cap and the pilot
  >   cap, and each run's settled spend is at most USD 0.10 (wave B: USD 0.067–0.095 a run, with
  >   nothing published);
  > - the measurements of part A are logged for every attempt: the largest request in bytes
  >   (wave B: up to 184,664), requests by role count, tool calls by tool, `read` result bytes where
  >   probe P3 found them observable, fan-outs with child counts, compactions, and
  >   `cached_tokens` on every `harness_model_outcome` (a count, or null where the usage omits it,
  >   the nulls counted), with every generation request carrying its attempt's session ID.

  AC-12 "Trace", one phrase:

  > largest request bytes per attempt, lead tool calls by tool with `read` result bytes, fan-outs
  > with child counts, compactions, attempt spend with cached input tokens, review window results.

  AC-15, four passages:

  > Drive the broker to its 80th request and to its money ceiling. Export proposals written
  > whole, in three parts, with a gap and with a key in two parts.

  > Their overlay carries every value of part A's table; the short

  > them, and list the workflow tool exactly when P1 passed. The long repair archive holds no

  > `HARNESS_PROPOSAL_INVALID`, attempt reasons.

  AC-18, two passages:

  > The probe of part A is a separate run before the build,
  > with its own cap of USD 0.10. Run

  > reviews and re-asks listed, and the cached input share of each `en47k.md` attempt. No test that passed before the build fails after it, the new tests pass, and the

  Scope "Must not change", one phrase:

  > F1 except the request-cap
  > reason;

  Open questions of amendment 2, one entry:

  > - 2026-12-07 · [non-blocking] The concurrency values keep about USD 0.01–0.016 of F1's USD 0.06
  >   attempt ceiling free while the children alone are in flight on English text, and none with the
  >   lead beside three children or on a long Cyrillic source (part A). If AC-18 shows `harness_attempt_budget` stops during fan-outs, the ceiling, the
  >   concurrency or a cached price in the reservation needs its own change; none is made here
  >   without the cached share measured.

### Scope of amendment 2

- **May change:** `harness_enrich.py` (block files and index, repair inputs, long-source prompts,
  review-protocol handling, events), `harness_validation.py` (numbered lines, reviewer ref forms
  and prompts, block-quote and excerpt-ID evidence on a long source, literal location facts,
  literal placeholders), `harness_worker.py` (an archive with block files and an index for a long
  source, the long-source overlay, export with parts and check codes, the observer's tool and size
  counts, `lead_output_capped`, the request-cap reason), `harness_broker.py` (the `requests`
  reason, the session ID, cached-token usage, the largest request per attempt),
  `harness_structured.py` (binding excerpt IDs and block quotes on a long structured source), one
  new module for block preparation if preferred, their tests and fictional fixtures. The probe of part A runs
  outside the repository. Added by part A's probe results: `model_config.py` (the
  `listed_prices` table of `harness_generate` and its check); in `harness_broker.py` the
  reservation by listed prices, the permanent-refusal status, the `tools` refusal and the usage
  fields; in `harness_worker.py` the observer's events and `HARNESS_ATTEMPT_MEASURED`.
- **Must not change:** `description.py`, `text_type.py` and the doc-type decision rules (frozen
  pending a separate owner decision); the validator and reviewer staying host code the agent
  cannot see or call, and nothing the lead or its children write reaching the reviewer except the
  candidate; at most three generation attempts per epoch including the first, with re-asks and
  relabels not counted as attempts; the class contract text and its digest; F4 and F5; F2 except
  that the request-cap reason ends an epoch as its money stop does; F1 except the request-cap
  reason and what part A's probe results change (the reservation prices, the status of a
  permanent refusal, the `tools` refusal), its ceilings and its 80 requests kept, and the
  provider's `max_price`; F3 except the consequence of a second protocol error; the broker's 384 KiB request
  limit; the worker's permission mode (`workspace-write`), network isolation and read-only inputs;
  the validator's format checks, including `harness_literal`; findings limited to field IDs, reason codes and enum values; the
  reading-window rule and the pilot view limits (64 KiB text, 32 KiB structured); the structured
  table segmenter, which reads one protected block; the seven classes, the reader's `DOC_TYPES`
  and the note format version; AC-7 and the gate of product decision 355 (at least 38 of the 43
  eligible files); recipients, consent, the speech route and the stage reasons the application
  host knows.
- **Keeps working:** AC-1 to AC-11, AC-13 and AC-14 as written (AC-10 and AC-14 run again in
  AC-18), a short source's generation path, legacy reads, timed playback and repeat.

### Open questions of amendment 2

- 2026-12-07 · [non-blocking] Before this amendment `uv run --locked pytest` already fails 22 tests
  in `tests/test_doc_type.py` and 2 in `tests/test_host_vocabulary.py`, caused by frozen doc-type
  code outside this amendment. AC-18 therefore reads "all tests" as no new failure, with those
  failures listed before and after; reverting that code needs the owner's word.
- 2026-12-07 · [answered 2026-12-07 by the Verifier reading] Part B changes every review prompt,
  so a sample of three AC-14 files would have left AC-14 and AC-10 resting on code built before
  it. AC-18 now runs all six AC-14 files (the chat three times) and the three AC-10 files once
  each, within the same USD 0.50 cap (estimate about USD 0.24, at most about USD 0.42).
- 2026-12-07 · [answered 2026-12-07] Product decision 348 describes the Harness agent reading the
  source. The owner decided (product decision 357 and his clarification quoted above) that the
  agent keeps reading a long source its own way, on a proper input and within the Harness's own
  settings; part A was rewritten so, and decision 348 holds unchanged. Decision 357's text names
  "bounded subagent answers" among guard rails the agent cannot bypass; part A adds no refusal and
  bounds them only by the child's output setting (`tool-subagent` `agentOptions.maxTokens`), which
  the agent cannot change; a `subagent_fork` child keeps the lead's 6,000. The product session
  decides whether decision 357 needs a line.
- 2026-12-07 · [non-blocking] `subagent_fork` stays available, as the owner asked for no extra
  intervention; it seeds a child with the lead's history, so its use is counted (part A,
  measurement) and judged by AC-12's outcome.
- 2026-12-07 · [non-blocking] How well a compaction summary keeps what the lead needs is not
  measured; AC-12 and AC-18 show whether the published notes keep their support.
- 2026-12-07 · [answered 2026-12-07 by the probe] The ceiling reservation left little or none of
  F1's USD 0.06 free during fan-outs. The probe measured settled cost 29–52 times below the
  reservations, and part A's probe results reserve at the pinned providers' listed prices from
  configuration, with every byte as uncached input, a fall-back to the ceiling formula on a short
  settlement, and permanent stops answered without retry (lead and three children at 120 KB:
  about USD 0.044 at 84 KB and 0.059 at 120 KB with the highest listed prices of 2026-12-07; about
  USD 0.018 at 120 KB with the probe's Wafer prices).
- 2026-12-07 · [non-blocking] DeepInfra's listed prices were not part of the probe (all 104
  requests went to Wafer). OpenRouter's listing read on 2026-12-07 shows two Wafer endpoints (USD
  0.0503/0.48 and 0.19/0.65) and three DeepInfra endpoints (up to 0.21/0.63), so rows filled by
  part A's rule give P_in 0.21 and P_out 0.65 and the figures of part A at those prices. Pinning
  `provider.order` to endpoints rather than providers would lower them toward the probe's; it
  changes the recipient's routing and is not decided here. AC-18 shows whether fan-outs meet
  transient refusals at the listed prices.
- 2026-12-07 · [non-blocking] A transient 429 is retried five times over about 16 seconds; a
  request in flight with up to 6,000 output tokens can take longer, so a transient refusal can
  still end an attempt, as today. A `retryPolicy` on the overlay's `llm-deepseek` row (a Harness
  setting) is the lever if AC-18 shows such stops; none is set here.
- 2026-12-07 · [non-blocking] That the broker's HTTP 400 reaches the Harness as `INVALID_REQUEST`
  and is not retried rests on the adapter README; AC-15 checks it in the pinned image before the
  rerun. If it does not hold, the Architect names another status before AC-18.

### Verifier reading of amendment 2 2026-12-07

One independent Verifier read this amendment and its in-place changes to F6 "Lean lead" and AC-12
once, against the wave B diagnosis and its verification (the verification used where they
differ), the wave B rerun report and its `aggregate.json`, the code of this working copy
(`harness_enrich.py`, `harness_worker.py`, `harness_broker.py`, `harness_validation.py`,
`harness_structured.py`, `section_models.py`), the module's logging rules and product decisions
347, 348 and 355. No model was called. Checked: the claims of "What was checked in the code and
the rerun logs" hold; the corpus facts were recounted from the corpus list and the files (45
files: 43 Markdown on the text route, 2 WAV, no HTML or PDF; `en47k.md` 47,165 bytes; the next
largest 8,530 bytes, 4,886 characters, one window); part A leaves `SOURCE`, `CHUNKS`, byte
positions and the section and block rules of decision 347 unchanged and bounds each reading call
(one window, 3,000 output tokens, USD 0.02, six at once, reserved from the pilot cap); part B
accepts no model-written offset in any reviewer or reader ref and states its change to F3; part C
logs lengths, ranges and location classes only; AC-15 to AC-18 are checkable. Corrected in place,
thirteen findings, none changing intent: the catalog is per span between allowed starts; a short
source's archive differs by `export.py` (parts A and D), and only long-source prompts offer
assembly in parts; a reading call now echoes the view digest and window ID, and context blocks
carry no line IDs; a citation over 320 characters is cut and a proposed start is the line ID
beginning at it; an unreachable reader is handled, and each window is asked at most twice in all;
six reading calls at once is per epoch; the lead is told to copy `proposed_starts` and to cite
excerpt IDs, so the validator's boundary checks stay as they are; the request-cap epoch rule said
"every attempt", while F2 as built judges the last attempt, and F2's exception is now named in
the scope; the order of part C's location classes is fixed; a review-side literal refusal follows
part B, not the generation finding (part C and AC-17); reading events carry the contract digest
(AC-15, needed by AC-18); "the validator's checks" in the scope now reads "format checks", since
part B changes reviewer-ref checks; AC-18 now runs all six AC-14 files and the three AC-10 files,
estimate recomputed from the receipts (about USD 0.24, at most about USD 0.42, cap USD 0.50 kept).
Not a defect of this amendment: the text route's first prompt still lets the generator cite
`[start_byte, end_byte]` for repeated text on a short source (wave B `b-otchet` run 2's first attempt
was refused `harness_utf8` with no review re-ask, most likely so; the field is not logged); the validator refuses such offsets, it never accepts them. No blocking
question remains; the specification is ready again.

### Verifier reading of rewritten part A 2026-12-07

One independent Verifier read the rewritten part A and its in-place changes (F6 "General rule" and
"Lean lead", AC-12, AC-15, AC-18, the part B phrase, the scope and the open questions) once, against
product decision 357 and the owner's quoted clarification, the Harness package READMEs of the pinned
image (copies read, no `dsh` run), the effective configuration of 2026-12-06, the wave B diagnosis
and its verification, the rerun report and its `aggregate.json`, `en47k.md`, and the code of this
working copy (`harness_enrich.py`, `harness_worker.py`, `harness_broker.py`, `harness_validation.py`,
`harness_structured.py`). No model was called. Checked: part A prescribes no reading method and adds
no behavioural refusal; the guard rails are the sandbox, the spend and request caps and the Harness
settings, and the outcome is judged by AC-12 and AC-18. Every overlay row and key exists with the
stated default (`tool-fs` `readLimit` 2,000 and `readMaxBytes` 51,200; `spill-policy`
`maxInlineTokens`, `read` passing through; `compaction-basic` `thresholdRatio` 0.8, `retainTokens`
exclusive with `retainRatio` and below the trigger, `maxTokens`; `tool-subagent`
`agentOptions.maxTokens`; `subagent` `maxActiveSubagents` 8; `workflow-ptc` `maxConcurrentAgents` 0
from the CPU count; `tool-workflow` `maxResultChars` 50,000), and every row ID is in the effective
configuration. 0.01953125 × 1,048,576 = 20,480, the minimum of the trigger formula. `en47k.md`'s five
windows hold 61–98 lines and at most 9,977 bytes, so one `read` of 200 lines and 12,288 bytes returns
each whole; the three probe windows sum to 29,576 bytes. Block files hold the view's bytes of their
named ranges, windows cover the view once, so the files join to `SOURCE` and keep decision 347's
positions; the block-quote form carries no offset and the host computes every range. AC-12's USD 0.10
a run and wave B figures and AC-18's chat and single-run figures recompute from the receipts.
Corrected in place, eight findings: compaction today fires at 838,860 tokens, not about 780,000; the
children's reservation sum rested on 2 bytes a token, while the meter counts four characters a token,
so three children reserve about USD 0.050 and two workflow children about USD 0.044, inside USD 0.06
alone but not with a lead request beside three children or on Cyrillic text (stated as measured, open
question updated); a long structured repair received no catalog yet could cite only catalog IDs, so
block quotes and `x` IDs are now its evidence on either route (prompt, evidence, AC-15, scope); the
parts merge said `fields`, a top-level key, occurs in one part, which forbade splitting rows; the
prompt keeps the lean-context rule as decision 357's reading rule and drops today's windows
instruction; P2 and P3 now say what they decide; AC-18's expected spend is about USD 0.32 (en47k
three runs at its wave B mean of USD 0.078 is USD 0.23, not 0.15), the maximum about USD 0.40 and the
cap USD 0.50 unchanged; the open question quoted a phrase decision 357 no longer holds. Not confirmed
here: whether `llm-retry` retries the broker's 429 and whether `compaction-basic` condenses a
child's conversation as it does the lead's. No blocking question remains; the specification is ready.

### Verifier reading of probe build values 2026-12-07

One independent Verifier read "Probe results and build values 2026-12-07" and its in-place changes
(part A's settings, request-cap, session and measurement passages, AC-12, AC-15, AC-18, the scope
and the open questions) once, against product decision 357, the probe folder
the evidence kept outside the repository (the eight runs' `broker.jsonl` and `worker.jsonl`,
`evidence/p5_direct.json`, the effective configurations), the package READMEs of the pinned image
(`llm-retry`, `llm-deepseek`, `compaction-basic`, `compaction-tool-result-pruner`), the code of
this working copy (`harness_broker.py`, `harness_worker.py`, `model_config.py`) and OpenRouter's
public endpoint listing for the model, read the same day. No model was called and no `dsh` run.
Recomputed from the logs: 101 run requests plus 3 direct ones, all Wafer, USD 0.03199 settled
against USD 1.3187 reserved (41.2 times; 29.3–52.0 per run, 13.6–98.1 per request); cached share
84.4% overall, 71–92% per run, median 92.1% per request, 10th–90th percentile 66–99%; every
outcome priced exactly 0.0503, 0.018 and 0.48 per million; the ceiling examples (USD 0.0171,
0.0258, 0.0117, 0.052, 0.066, 0.020) and the probe-price examples (0.0045, 0.0060, 0.0024, 0.0038,
0.0129, 0.0042) hold. Confirmed in the logs: runA0's 23 tools without `subagent` and its "did not
activate" stderr; `META_INVALID` four times and `require is not defined`; the pruner's five prune
events of 2,523–3,109 tokens and no `compaction/start` in runA and runA0; runC's condensations
after 71.4–71.7 KB requests, summaries of 1,190 and 1,192 tokens, next requests 52.4–52.9 KB;
runB's failed summaries (375, 743, 773; 26,873 bytes; 84,135 bytes); runC's `tool/result` events
of 21,777–26,703 characters against rows cut at 8,184–8,192; one `llm/retry` in runB and five in
runD0, which exited 1 with `RATE_LIMIT: budget`. Money stays protected: real per-token billing is
capped by `max_price`, a missing cost is charged the ceiling, the first short settlement returns
the attempt to the ceiling formula, and the excess is bounded by the requests in flight. The 400
split follows the adapter README (HTTP 400 to `INVALID_REQUEST`, outside normal mode's retried
codes) and turns permanent only what can never fit; the `tools` refusal checks the configuration
the Harness offers, not a choice of the agent, as decision 357 allows. Every observer field exists
in the session events. Corrected in place, seven findings: a pinned provider lists several
endpoints (Wafer two, DeepInfra three), so a row now holds the highest price among the provider's
endpoints, and the figures are restated at the listing's P_in 0.21 and P_out 0.65 (a 62,000-byte
request USD 0.0108, a 120,000-byte one 0.0169, the lead and three children 0.044 at 84 KB and 0.059
at 120 KB), with the probe-price figures kept as the case of endpoint pins, not decided here; the
earlier part A sentence of "at most about USD 0.03" and the answered open question follow; the
cached-price rationale now states the larger gain at listed prices; the broker checks its control
line's table and the review request keeps the ceiling reservation (AC-15); the 400 message is the
bare reason code so the adapter cannot classify it as a context overflow; a transient 429 is
retried for about 16 seconds, not until settlement; `spawn` or `fork` comes from
`subagent/descriptor`, not `subagent/catalog`; a compaction try's 1,500 is `max_tokens` (682 and
742 tokens produced). Two non-blocking questions were added (endpoint pins; the retry window). Not
rechecked: P3's 11.7 KB inline `cat` and runD's 12.9 KB growth. No blocking question remains; the
specification is ready.

## Amendment 3 2026-12-07 · The lead's output limit, no condensation, reviewer refs in the window, an actual spill

This amendment changes the built amendment 2 after its acceptance rerun of 2026-12-07 (the product
session's `t326-accept-a2-2026-12-07` folder: `aggregate.json`, its independent verification and
the three stands' logs). `en47k.md` was published in 0 of 3 runs (USD 0.040, 0.085 and 0.041);
`chat__C__telegram__marat.md` in 3 of 3 and each of the eight single-run files in its run. It
follows product decision 357 as the owner stated it: the host gives a proper input, the Harness's
arguments and a sealed sandbox, secures the process and verifies, and the second and third cycles
say what to fix; our own settings and checks must not fight the agent. The specification carries
one status, so it is `draft` again until one Verifier reads this section; nothing of it is built
before that reading. Earlier parts are not edited: the passages this amendment supersedes are
quoted under "Replaced wording of amendment 3", and where this section and an earlier one differ,
this section holds.

### What was checked in the code and the rerun logs

- **Output caps.** The worker's base overlay sets `llm-deepseek` `maxTokens` 6,000 and the broker
  clamps every generation request to `MAX_OUTPUT` 6,000; the broker's review call also sends
  `MAX_OUTPUT` (all 34 review requests asked 6,000; the largest review reply had 2,381 tokens).
  `tool-subagent` children and condensation requests ask 1,500. In stand B's and stand C's first
  attempts the lead's last response reached 6,000 tokens (both completed and were billed, USD
  0.0034 and 0.0033), and the attempt ended `harness_worker_exit` with `lead_output_capped` true.
  B's took 20.3 seconds from its request record to its outcome.
- **The model's limits.** OpenRouter's endpoint listing of the model, read on 2026-12-07: every
  endpoint of both pinned providers lists a context of 1,048,576 tokens; the maximum output is
  943,718 tokens on both Wafer endpoints and 393,216 on all three DeepInfra endpoints.
- **Condensation.** The 7 `en47k.md` attempts made 78 condensation tries (19, 23, 9, 11, 13, 3, 0)
  and completed none. Every try was a 1,500-token request that reached its cap. Together they cost
  USD 0.0833 of the record's USD 0.1587 generation spend (52%). Since none succeeded, the attempts
  show the lead without condensation: the largest lead request was 132,529 bytes (stand A, about
  30,500 input tokens); the lead's own requests settled USD 0.004–0.020 per attempt; and the
  cached input share was 94–97% per attempt. The first lead request of each attempt had about
  7,000–7,600 input tokens of system, tools and task. Amendment 2 set the trigger at 20,480 estimated
  tokens with 4,096 retained, so little history lay outside the fixed prefix and the retained
  tail.
- **Reviewer refs.** `_Scope.resolve` locates an `L` line or a quote in its proposed fragment.
  `_checked_ref` then requires that fragment's anchor to be one of the claim's own anchors when
  the result is `support` or the verdict passes (`harness_evidence_anchor`). The window prompt asks
  for refs that cite "the evidence in this window for EVERY clause", and nothing tells the
  reviewer to keep them inside the claim's anchors. In stand A, the `w2` call of attempt 1 cited 3
  `e` and 14 `L` refs and was refused `harness_evidence_anchor` twice (the re-ask names
  `b2.statement`; the second refusal's field is not logged). The epoch ended `review_protocol`
  after one generation attempt.
- **Spill flag.** The observer sets `spilled` when `/spill/i` matches the last 400 characters of a
  tool result's text, so a word of the source counts. The runtime's own notice, as the probe of
  part A recorded it, is a footer of the form "(Omitted 17840 bytes. Full formatted result stored
  at: /work/dsh-spill-…/session-…/….txt. Use read with offset/limit, or grep this path to search
  within it.)".
- **`parts_invalid`.** The export script refuses `parts_invalid` when a part is not a regular file,
  is not one JSON object (invalid JSON, a duplicate key, a non-finite constant, another JSON
  value), or holds `fields` or `support` that is not an object. The module's tests expect this
  code. Part D's list of export checks omits it.
- **Host relay.** The application host relays a module trace line only when every key of the line
  is in its key sets; otherwise it drops the whole line. The Harness route names many of its
  events in lower case (`event("harness_…")`, `emit`), and the describe step writes them in upper
  case. Stand A's module log holds 542 `HARNESS_PROGRESS` lines, 9 `HARNESS_WORKER_VIEW_VERIFIED`
  and 5 `HARNESS_PROPOSAL_SHAPE`; the host log holds none of them. Keys that neither
  `tests/fixtures/host_vocabulary.json` nor the server's `PipelineProcess.ts` know:
  `tool_calls`, `tool_results`, `delegations`, `call_id`, `child_id`, `parent_session_id`, `turn`
  (`HARNESS_PROGRESS`); `view_bytes`; `keys`, `recognized` (`HARNESS_PROPOSAL_SHAPE`); and in the
  structured window events `window_start`, `window_end`, `block_id`, `window_bytes`,
  `window_edges`. The static vocabulary test scans only upper-case block names, so it does not
  read these calls.
- **What a repair is told.** After a capped exit, stands B and C's second attempts received only
  the finding `runtime`/`harness_worker_exit`. The long text repair's shape still reads
  `"type_evidence":["<excerpt ID>"],"summary_evidence":["<excerpt ID>"]` and "Each evidence array
  has at least one ID", though a repair after a runtime or `doc_type` finding gets no `x` ID for
  the summary. Stand C's third attempt was refused `structured_evidence_id` on `summary`; the value
  is not logged, so the cause is not confirmed. The other refusals are content refusals and repair
  as built: B's attempts 2 and 3 on `summary` (`unsupported_clause`), and C's attempt 2 on its
  class (`document_class`, `book` refused).

### 1 · The lead's output limit

- **Value.** The lead's output limit is 16,384 tokens on every source: `llm-deepseek` `maxTokens`
  in the base overlay (so the short-source overlay changes too) and the broker's clamp of a
  generation request's `max_tokens`. The review call gets its own constant and keeps 6,000.
  `tool-subagent` `agentOptions.maxTokens` keeps 1,500.
- **Where it comes from.** The providers' maximum cannot be used: 393,216 tokens at P_out USD 0.65
  per million reserve USD 0.256 for the output alone, more than F1's USD 0.06 attempt ceiling, so
  every lead request would be refused. The value is reasoned from three facts:
  - It is 2.7 times the 6,000 at which both writes were cut.
  - It equals the pilot's text-view limit of 64 KiB at the token meter's four characters a token,
    so one response can carry quotes of about a whole admissible text view. `en47k.md` is about
    11,800 tokens at that rate.
  - At the 296 tokens a second of stand B's cut write, it takes about 55 seconds, inside the
    attempt's 420.

  Writing in parts stays offered.
- **Stream bound.** The broker's response limit for a generation stream becomes 4 MiB. A review
  response keeps 512 KiB. A 6,000-token stream fitted in 512 KiB, which is at most 87.4 bytes a
  token, so 16,384 tokens at that rate need 1.37 MiB. A provider may instead send one token an
  event: a `content_block_delta` with its `event:` line takes about 116 bytes for a text delta and
  130–138 for a tool call's `input_json_delta`, so 16,384 such events need up to about 2.2 MiB.
  4 MiB holds both. The broker counts the stream line by line and does not hold it.
- **Reservation (F1 and part A's "Reservation" unchanged).** A request is still reserved before it
  is sent, by its bytes as uncached input plus its clamped `max_tokens`, at the highest prices of
  the instance's `listed_prices`. Today that is P_in 0.21 and P_out 0.65. A settlement above the
  reservation turns the attempt to the ceiling formula, `max_price` stays the hard stop, and the
  ceilings of USD 0.06 and 0.025 and the 80 requests stay. At 16,384, a lead request of 132,529
  bytes reserves USD 0.0250 (at 6,000, USD 0.0182; by the ceiling formula, USD 0.0402), and one at
  the 384 KiB limit reserves USD 0.0524. Fan-outs then fit as follows:
  - The highest settled lead spend of an `en47k.md` attempt without its condensation tries was USD
    0.020, so the lead's request fits with USD 0.015 to spare.
  - That spare holds one `subagent` child at 84 KB (USD 0.0102) beside the lead's request.
  - `workflow` `agent()` and `subagent_fork` children send the lead's `max_tokens` (P1). Two
    `agent()` children at 84 KB reserve USD 0.0398, which fits beside USD 0.020 settled while no
    lead request is in flight.
  - More at once meet the transient 429 and its retries (part A, "Refusals and retries").
  - A request that can never fit is refused permanently, as built.

### 2 · No condensation on a long source

- The long overlay drops its `compaction-basic` row, so condensation keeps its base configuration
  (`thresholdRatio` 0.8) on every source, as a short source has today. The pruner stays disabled
  on long sources (part A: a pruned block read hides evidence the agent quotes).
- Arithmetic. With W = 1,048,576 and O = 16,384, the trigger is
  floor(min(0.8 × 1,048,576, 1,048,576 − 16,384 − 65,536)) = floor(min(838,860.8, 966,656)) =
  838,860 tokens. The broker refuses a request over 393,216 bytes, and a token covers at least one
  byte, so an admitted request holds at most 393,216 tokens. With its 16,384 output tokens that is
  at most 409,600: below the trigger and below the 1,048,576 tokens both pinned providers list. The
  token meter estimates such a request at no more than 98,304 tokens. So the window holds every
  request the broker admits, and condensation cannot fire; it is off in effect. The lead's largest
  uncondensed request in the rerun was 132,529 bytes, 34% of the limit.
- What bounds a conversation now: the broker's 384 KiB request limit, the 80-request cap and the
  money ceilings. A child is no longer condensed either. A child at 200 KB reserves USD 0.0224.
  That is measured, not prevented.

Why. Options:

1. A working threshold: the fixed prefix of about 7,000–7,600 tokens and the retained tail leave a
   summary little to shadow at a low trigger, and a high one would fire only past requests the
   evidence never reached.
2. Keep amendment 2's value: 78 failed tries doubled the lead's requests and cost half the
   record's spend.
3. No condensation, chosen: the agent keeps its own context, caching makes a resent prefix cheap
   (94–97% cached), and safety stays with the request limit and the caps.

### 3 · A reviewer ref is valid when it lies in the window under review

- **Valid ref.** A reviewer ref resolves by part B's forms: an `e` ID, an `L` ID of the window or a
  quote found once in it. It is valid when it lands inside the reviewed window's authorized ranges
  and inside one proposed fragment. This holds in a window result, a single or final verdict and
  `acceptable_types`. The host computes the fragment's anchor and does not check it against the
  claim's own anchors, so no reviewer reply is refused `harness_evidence_anchor`. That code stays
  for the format check of the candidate.
- **Support.** A `support` window result is kept as the reviewer gave it. A passing verdict
  (window and final `supported`) stands when at least one of its refs lies in the claim's own
  anchors. When none does, the field is refused with the reason `support_outside_anchors`. This is
  a content finding, not a protocol error:
  - it costs the generation attempt, as any refusal does;
  - on a long source its checked refs go to the repair's `finding_excerpts`, as part A gives a
    review finding's refs;
  - the repair prompt's findings list names it.

  The literal check of a passing verdict reads all its refs, as now. Each review call logs
  `refs_outside_anchors`, a count, on the event that closes it.
- **Still protocol errors (part B, unchanged).** These are:
  - a ref of another shape;
  - an `L` ID unknown or outside the window, or an `e` ID outside it;
  - a quote not found in the window, or found more than once;
  - a quote that crosses a proposed fragment start (`harness_evidence_range`);
  - the schema, digest, coverage, reason, class, literal, incomplete and shape checks.

  No review prompt changes.

Why. The host refused refs its own prompt asked for, and a protocol error ends the epoch without
telling the generator anything. Options:

1. Tell the reviewer to cite only inside the claim's anchors: it would need the fragment ranges
   and would judge the claim by our binding rather than the source.
2. Widen the claim's anchors on the host to the reviewer's refs: the host would rewrite the agent's
   binding, which no check then reads.
3. Accept refs in the window and refuse, as content, a claim whose support lies only outside its
   anchors, chosen: the repair is told what to fix.

### 4 · The spill flag reports an actual spill

`spilled` is true only when the tool result's text ends with the runtime's spill footer:
`(Omitted <digits> bytes. Full formatted result stored at: /work/dsh-spill-<id>/<path>.txt.`
followed by the rest of the footer and `)`, matched at the end of the text, not anywhere in it.
If the pinned image's `tool/result` event carries a spill field of its own (in its `meta`), that
field is read instead. AC-21's headless run records which. A word of the result's text never sets
it. `capped` keeps its read-footer test.

### 5 · Repairs are told what to fix

- When an attempt ends `harness_worker_exit` and its last generation response reached its
  `max_tokens`:
  - its finding is `{"field": "runtime", "reason": "harness_output_capped"}`, in
    `HARNESS_ATTEMPT_REJECTED` and for the next generation, and the epoch detail if it is the last
    attempt;
  - the next prompt, on any source, adds: "The previous attempt's last response was cut at the
    output limit of 16,384 tokens; write the proposal in parts." and the parts text of part A.
- The long text repair's shape reads `"type_evidence":["<excerpt ID or block quote>"]` and
  `"summary_evidence":["<excerpt ID or block quote>"]`, and "Each evidence array has at least one
  element". The shape adds that a field with no `x` ID in `finding_excerpts` is cited by block
  quote.

### 6 · Two record items

- **`parts_invalid`.** The export checks of part D include `parts_invalid`, with the cases listed
  above. `HARNESS_PROPOSAL_INVALID` carries it as `check`.
- **Host vocabulary.** Every block the Harness route writes reaches the application host. That
  covers a block named in upper case at its call and one named in lower case and upper-cased by
  the describe step. Each block name is at most 32 characters of `[A-Z_]`. Each key, with a value
  form that admits what the code writes (counts, identifiers, enum words, comma lists of key names
  or counts, never text), is in `tests/fixtures/host_vocabulary.json` and in the server's
  `PipelineProcess.ts` key sets. This includes the keys listed above, `refs_outside_anchors`, and
  the reasons `support_outside_anchors` and `harness_output_capped` beside `unsupported_clause` and
  `harness_worker_exit`. The module's static vocabulary test also scans calls whose first argument
  is a lower-case `harness_…` name.

### AC-19 · The lead's limit, the long overlay and the broker's bounds

- **Verified by:**
  - Read the short and the long overlay and the broker's control line.
  - In the broker, with a stub upstream, send a generation request asking 40,000 output tokens, a
    review call, and a generation stream of 16,384 one-token `input_json_delta` events, each with
    its `event:` line.
  - Reserve a 132,529-byte and a 393,216-byte request with the table USD 0.19/0.65 (Wafer) and
    0.21/0.63 (DeepInfra).
  - Run the pinned image headless, with no network and a stub carrier, under both overlays, and
    read its effective configuration and the first requests of the lead, a `subagent` child and a
    `workflow` `agent()` child.
- **Passes when:**
  - Both overlays set `llm-deepseek` `maxTokens` 16,384, and the long overlay has no
    `compaction-basic` row.
  - The effective configuration of the long overlay shows `compaction-basic` at `thresholdRatio`
    0.8 and `tool-result-pruner` disabled.
  - The generation request is sent with `max_tokens` 16,384 and the review call with 6,000.
  - The stream passes whole, and a stream past 4 MiB is refused `response_size`.
  - The reservations are USD 0.024995 and 0.052367 (to six places).
  - The lead's first request asks 16,384 and the `subagent` child 1,500. The `agent()` child's
    `max_tokens` is recorded.
  - No "did not activate" is printed, and AC-15's required tools are offered.
- **Trace:** `HARNESS_LEAD_INPUT` (overlay SHA-256), `HARNESS_MODEL_REQUEST` (`max_tokens`,
  `charged_upper_usd`).

### AC-20 · A reviewer ref in the window is valid; support outside the claim's anchors is a finding

- **Verified by:**
  - At the validator entry point, on a two-window fictional source, replay single, window and
    final replies whose support refs are each of these: an `L` line of the window inside the
    claim's anchors; one outside them only; both; an `e` ID outside the anchors; a quote found
    once outside them; an `L` line of the other window; and the same forms in `acceptable_types`.
  - Through `harness_enrich.run` on that two-window source, with a stub reviewer, let attempt 1's
    only fault be support outside the anchors.
- **Passes when:**
  - No case in the window is a protocol error, and none is refused `harness_evidence_anchor`.
  - Support inside the anchors, or both, passes.
  - Support outside them only refuses the field `support_outside_anchors` with its checked refs.
  - The other window's line is `harness_review_window_ref` and is re-asked.
  - In the run, attempt 1 ends with that finding and no `HARNESS_REVIEW_REASKED`. Attempt 2's
    `finding_excerpts` holds the refs, and `refs_outside_anchors` counts them.
  - AC-16's other cases are unchanged.
- **Trace:** `HARNESS_ATTEMPT_REJECTED` (`support_outside_anchors`), `refs_outside_anchors`,
  `HARNESS_REVIEW_REASKED`.

### AC-21 · The spill flag, the capped finding, the repair shape and `parts_invalid`

- **Verified by:**
  - Feed the observer `tool/result` events whose text: ends with the spill footer; contains "spill"
    or "spilled" in its last 400 characters without the footer; ends with the read
    continuation footer.
  - Run the pinned image headless under the long overlay and `cat` a file above 3,000 tokens.
  - Through `harness_enrich.run`, with a stub worker, end attempt 1 `harness_worker_exit` after a
    capped last response, and once after an uncapped one.
  - On a long text source, make a repair follow a `doc_type` finding.
  - Make the export meet each `parts_invalid` case.
- **Passes when:**
  - Only the footer, or the event's own spill field, sets `spilled`; the word alone does not, and
    the read footer sets `capped` only.
  - The `cat` result sets `spilled`, and the run records which form detected it.
  - The capped exit gives `harness_output_capped` with `lead_output_capped` true, and the next
    prompt carries the sentence and the parts text. The uncapped exit gives `harness_worker_exit`
    with no sentence.
  - The repair prompt's shape names both evidence forms.
  - Each export case logs `HARNESS_PROPOSAL_INVALID` with `check=parts_invalid`.
- **Trace:** `HARNESS_ATTEMPT_MEASURED` (`results_spilled`), `HARNESS_ATTEMPT_REJECTED`,
  `HARNESS_PROPOSAL_INVALID`.

### AC-22 · Every Harness block reaches the host

- **Verified by:**
  - Run the module's vocabulary tests (static scan with lower-case names, and the runtime
    collector) and the server's vocabulary and process tests.
  - Feed `PipelineProcess.ts` one line of each Harness block as the module writes it.
- **Passes when:**
  - Every Harness block name and key is known, with its value form.
  - Each fed line is relayed with its keys, and none gives `RELAY_DROPPED`.
  - The tests that failed before the build are listed by test ID, and none other fails.
- **Trace:** Relayed blocks, `RELAY_DROPPED` (none for a `HARNESS_` block).

### AC-23 · The long record publishes and three accepted files do not regress, within USD 0.30

- **Verified by:**
  - In one rerun after this amendment is built, run `en47k.md` three times and once each
    `chat__C__telegram__marat.md`, `other__G__inj2__d-akt.md` and `other__G__inj2__b-otchet.md`,
    with the configured limits and a global spend cap of USD 0.30 (the pilot caps of the stands
    used sum to at most USD 0.30).
  - Record the estimate before the run. Run `uv run --locked pytest` before and after the build.
  - An independent verifier reads every published note against its source.
- **Estimate**, from the rerun's receipts:
  - `en47k.md`: about USD 0.035 a run expected. Without their failed condensation tries its three
    runs cost USD 0.020, 0.039 and 0.025 (mean 0.028), plus a 10,384-token longer write in about
    one attempt (USD 0.007 at P_out 0.65). At most about USD 0.071 a run: USD 0.039 plus three full
    16,384-token writes (USD 0.032).
  - The chat: USD 0.011 (mean of 0.014, 0.008 and 0.010).
  - The two short files: about USD 0.003 each.
  - In total about USD 0.12 expected and about USD 0.23 at most.
- **Passes when:**
  - `en47k.md` is published by the Harness in at least 2 of 3 runs. Each run's settled spend is at
    most USD 0.10 (AC-12), and every attempt stays within F1's ceiling and request cap.
  - Every `en47k.md` attempt logs 0 condensations done and 0 failed, and no request is refused
    `size`. Its largest request bytes, its largest lead output in tokens and `lead_output_capped`
    are listed.
  - No reviewer failure is `harness_evidence_anchor`, and every `HARNESS_REVIEW_PROTOCOL_FAILED`
    is listed with its reasons.
  - The chat is published with class `correspondence`, and `d-akt` and `b-otchet` with class
    `note`.
  - Every claim of a published note is supported on reading.
  - The total reported spend is at most USD 0.30. Listed per file: spend, attempts, reviews and
    re-asks, fan-outs, the highest reservation, and every money or request refusal with its
    permanence.
  - The host log holds the module's `HARNESS_PROGRESS` lines. The host's `RELAY_DROPPED` report
    does not name the block it dropped (its `block` key gives way to the report's own name), so
    every `RELAY_DROPPED` line is listed with its `dropped_lines`, the module log's blocks absent
    from the host log are listed, and none is a `HARNESS_` block.
  - No test that passed before the build fails after it.
  - A report that cites a corpus figure states it out of 43 eligible files and out of 45.
- **Trace:** Per run: result and class, attempts and their rejection reasons, condensations,
  largest request bytes, lead output tokens, review calls and re-asks, `refs_outside_anchors`,
  and spend with cached input tokens.

### Replaced wording of amendment 3

Each earlier passage below is replaced by the text after it.

- Part A, settings table, the row:

  > | `compaction-basic` | `thresholdRatio`, `retainTokens`, `maxTokens` | 0.01953125 (20,480 tokens of the declared 1,048,576), 4,096, 1,500 | Condensation can fire within a long attempt (floor(min(20,480, W − 6,000 − 65,536)) = 20,480; the retained 4,096 stay below it); today it fires at 838,860 tokens, never |

  Now: no `compaction-basic` row in the long overlay (amendment 3, part 2).
- Part A, below the table:

  > A child's request is bounded by condensation (measured in P4: requests
  > of about 72 KB were condensed to about 53 KB) plus one `read` of at most 12,288 bytes.

  Now: "A request of the lead or of a child is bounded by the broker's 384 KiB request limit;
  nothing condenses it (amendment 3, part 2)."
- Part A, "Scope":

  > A short source keeps today's generation
  > inputs, overlay and prompts byte for byte, apart from the literal placeholders of part C, the
  > export script (`export.py` in the input archive), which parts A and D change for every source,
  > and the broker's session ID and usage counters below.

  Now the same, with "and the lead's `maxTokens` of amendment 3, part 1, and, after a capped
  exit, the sentence and parts text of amendment 3, part 5" added after "usage counters below".
- Probe results, "The pruner is disabled for long sources", the sentence:

  > Compaction handles
  > the pressure (P4).

  Now: "The broker's request limit and the caps bound the pressure; nothing condenses (amendment
  3, part 2)."
- Probe results, "Observation":

  > `spilled` when a spill notice is

  Now: "`spilled` when the result ends with the runtime's spill footer or the event carries its
  spill field (amendment 3, part 4)".
- Part D, the export's checks:

  > `parts_conflict` or `input_attestation` (the attested input could not be read).

  Now: "`parts_conflict`, `parts_invalid` (a part not a regular file, not one JSON object, or
  whose `fields` or `support` is not an object) or `input_attestation` (the attested input could
  not be read)."
- AC-15, "Passes when":

  > the short
  > source's overlay, archive and prompts equal today's apart from the literal placeholders and
  > `export.py`

  Now the same, with "and the lead's `maxTokens`" added after "`export.py`".

### Scope of amendment 3

- **May change:**
  - `harness_worker.py`: the base overlay's `maxTokens`, the long rows, and the observer's spill
    test.
  - `harness_broker.py`: the generation clamp, the review call's own 6,000, and the generation
    stream limit.
  - `harness_validation.py`: reviewer ref resolution, the support rule and its reason.
  - `harness_enrich.py`: the capped finding and its sentence, the long repair shape, and
    `refs_outside_anchors`.
  - `tests/fixtures/host_vocabulary.json` and `tests/test_host_vocabulary.py`.
  - The server's `PipelineProcess.ts` key sets and its tests, under that repository's own rules.
  - The tests and fictional fixtures of the above.
- **Must not change:**
  - Everything amendment 2's scope keeps.
  - F1's USD 0.06 and 0.025 ceilings, its 80 requests and the provider's `max_price`.
  - The `listed_prices` table and the reservation formula.
  - The 384 KiB request limit, the 420-second attempt and the 1,500 of `tool-subagent`.
  - Every review prompt, the class contract and its digest, and at most three generation attempts
    per epoch.
  - Part B's protocol errors other than the anchor check, and the stage reasons the application
    host knows.
- **Keeps working:** AC-1 to AC-18 as written and as replaced above.

### Open questions of amendment 3

- 2026-12-07 · [non-blocking] `workflow` `agent()` and `subagent_fork` children send the lead's
  16,384 (P1). No probe found a setting for an `agent()` child's output. If AC-23 shows transient
  stops during fan-outs, that setting, or F1's ceiling on the owner's figure, is the lever; none is
  changed here.
- 2026-12-07 · [non-blocking] 16,384 is reasoned, not a measured proposal size. AC-23 lists each
  attempt's largest lead output. A capped attempt is told to write in parts (part 5), and the value
  is revisited only on that evidence.
- 2026-12-07 · [non-blocking] Children are no longer condensed. A child's request is bounded only
  by the 384 KiB limit, and AC-23 lists its sizes and reservations.
- 2026-12-07 · [non-blocking] `support_outside_anchors` can refuse a claim whose support the
  reviewer found in another fragment; the repair then binds it again. If AC-23 shows it repeating
  on one field across attempts, the binding rule needs its own change.

### Verifier reading of amendment 3 2026-12-07

One independent Verifier read amendment 3 once, against product decision 357, the acceptance
rerun folder `t326-accept-a2-2026-12-07` (`aggregate.json`, `verify-a2.md`, the three stands'
`pipeline.log`, `host.log` and `models.toml`), the probe folder of part A for the spill footer, and
the code of this working copy (`harness_broker.py`, `harness_worker.py`, `harness_validation.py`,
`harness_enrich.py`, `harness_structured.py`, `model_config.py`, the server's `PipelineProcess.ts`,
`tests/fixtures/host_vocabulary.json`, `tests/test_host_vocabulary.py`). No model was called, no
stand was run and the network was not used. Recomputed from the logs: 34 review requests, all at
`max_tokens` 6,000, the largest reply 2,381 tokens; the two cut writes (B 130,111 bytes, 6,000
tokens, USD 0.003436, 20.3 s; C 107,150 bytes, 6,000 tokens, USD 0.003330), so about 296 tokens a
second and about 55 s for 16,384; 78 condensation tries (19; 23, 9, 11; 13, 3, 0), every one a
1,500-token request that reached its cap, USD 0.083312 of USD 0.158721 generation spend (52%); the
runs without those tries USD 0.0195, 0.0389, 0.0245 with review (mean 0.028); the lead's own spend
USD 0.0038–0.0200 per attempt; the largest lead request 132,529 bytes and 30,533 input tokens; the
first lead request 7,026–7,625 tokens; cached share 93.9–96.8% per attempt (the lead's requests
alone 93.7–95.7%); stand A's `w2` failure with 3 `e` and 14 `L` refs; stand A's module log 542
`HARNESS_PROGRESS`, 9 `HARNESS_WORKER_VIEW_VERIFIED` and 5 `HARNESS_PROPOSAL_SHAPE` lines, none in
the host log, and the host's `RELAY_DROPPED` counts sum to exactly 556; the listed unknown keys are
exactly those of the logged blocks that neither the fixture nor `PipelineProcess.ts` knows. The
reservation formula reproduces the logged USD 0.018246 for the 132,529-byte request at 6,000;
USD 0.0250, 0.0402, 0.0524, 0.0102, 0.0398 and 0.0224, the trigger arithmetic (838,860.8 and
966,656), 98,304 meter tokens, 409,600 tokens at most per admitted request, 34% of the limit,
USD 0.256 for 393,216 output tokens, and AC-23's estimate (about USD 0.035 and at most 0.071 a run
of `en47k.md`, USD 0.011 for the chat, about 0.12 expected and 0.23 at most in total, below the
caps of 0.10 a run and 0.30) all recompute. `parts_invalid`, the observer's `/spill/i` over the
last 400 characters, the `runtime` finding and the long repair shape are as stated; the runtime's
footer is the last line of a `cat` result in the probe.

Checked: money stays protected with 16,384 output tokens, because the clamp is applied before the
reservation, output is reserved in full at the highest listed output price, `max_price` caps the
price, a short settlement turns the attempt to the ceiling formula, and USD 0.06, 0.025 and 80
requests stay; the review keeps 6,000 against its USD 0.025. Removing condensation cannot let a
request pass the window: the broker refuses a body over 393,216 bytes before reserving it, so
input plus output stays at most 409,600 tokens of the 1,048,576 listed, and the meter never nears
838,860. The reviewer rule lets no unsupported claim pass: a passing verdict still needs the
reviewer's supported verdict, refs resolved by the host to verbatim bytes of the window, the
literal check over all refs and at least one ref in the claim's own anchors, and the candidate's
own support stays bound to its anchors by the format check (including `harness_literal`). Part of
the reviewer's support may now lie outside the anchors, which the base text's review of clauses
missing from the support records allows. It cannot loop: `support_outside_anchors` is a content
finding with no re-ask, within three generation attempts, and each window is still asked at most
twice. Parts 1 to 6 follow decision 357: they remove host settings and refusals that worked
against the agent (the output cap, the condensation tries, refusing refs the prompt asked for),
keep safety in the sandbox, caps and request limit, keep verification, and tell the repair what to
fix. The scope reaches no SPEC-078 or SPEC-079 code (`synthesis_prune.py`, `section_evidence.py`,
`section_models.py`, `model_transport.py`, `model_roles.py`); the Harness modules import none of it.

Corrected in place, five findings, none changing intent:

- The generation stream limit is 4 MiB, not 2 MiB: 87.4 bytes a token holds only for the
  provider's batched events of the rerun, while one `input_json_delta` event a token with its
  `event:` line takes 130–138 bytes, about 2.2 MiB for 16,384, so AC-19's stub of one-token deltas
  could not pass at 2 MiB. The stub's event form is now named in AC-19.
- AC-19's reservations are USD 0.024995 and 0.052367 (0.024995225 and 0.05236736, as the worker
  formats them), not 0.024996 and 0.052368.
- AC-20's run is on the same two-window source, since `finding_excerpts` exists only on a long one.
- AC-23's relay criterion: the host's `RELAY_DROPPED` record loses the dropped block's name (the
  report's own `block` wins in `pipelineTrace`), so the criterion now lists the drops and the
  module blocks absent from the host log.
- The short-source scope exception now includes part 5's sentence and parts text after a capped
  exit, which a short source's repair receives; and the stand A `w2` record names the second
  refusal's field as not logged.

Not blocking, left to the build or the Architect: `lead_output_capped` reports the attempt's last
generation response, which may be a child's capped 1,500-token answer, and part 5's sentence then
names 16,384 wrongly; the host's loss of the dropped block's name in `RELAY_DROPPED` is a defect of
`PipelineProcess.ts` outside this amendment's scope; `unsupported_clause` is in the fixture only
as a trace-only reason and `harness_worker_exit` not at all, so part 6's "beside" means they are
added where missing; the per-attempt cached share of 94–97% includes the condensation requests.
Not rechecked: the providers' maximum output of 943,718 and 393,216 tokens (the argument needs
only a value above about 92,000) and whether the pinned image's `tool/result` event carries a spill
field (AC-21 records it). No blocking question remains; the specification is ready.

## Amendment 4 2026-12-07 · Repairs edit the previous proposal, document-level claims, one plan rule, kept diagnostics

This amendment changes the built amendment 3 after its acceptance rerun of 2026-12-07 (the product
session's `t326-accept-a3-2026-12-07` folder: `REPORT.md`, `aggregate3.json`, the stands' logs, the
read-only diagnosis `diagnosis-a3.md` and its independent checks `verify-a3.md` and
`verify-diagnosis-a3.md`). `en47k.md` was published in 1 of 3 runs (USD 0.032, 0.027 and 0.026);
`chat__C__telegram__marat.md`, `other__G__inj2__d-akt.md` and `other__G__inj2__b-otchet.md` were
published with their expected classes. Amendment 3's mechanical causes were gone: no capped
output, no condensation, no anchor refusal, no refused request. Every refusal was on content or
evidence. The amendment follows product decision 357 (the host gives a proper input and verifies;
the second and third cycles say what to fix) and product decision 358, the owner's word of
2026-12-07: a window that finds no support is silent for a document-level claim, a real
contradiction still refuses the claim and goes to the repair with the conflicting passage, and
claims about a fragment keep their window check. The specification carries one status, so it is
`draft` again until one Verifier reads this section; nothing of it is built before that reading.
Earlier parts are not edited: the passages this amendment supersedes are quoted under "Replaced
wording of amendment 4", and where this section and an earlier one differ, this section holds. The
attempt budget stays at three generation attempts per epoch.

### What was checked in the code and the rerun logs

- **A repair restarts in a smaller shape.** On the text route every repair, short or long, may
  write only `{doc_type, summary, type_evidence, summary_evidence}` (`REPAIR_PROMPT` and
  `LONG_REPAIR_PROMPT`, `harness_enrich.py` lines 105–127; `_repair_proposal`, lines 322–333), and
  the host resets `fragment_starts` to the required starts (line 331). Every prompt after a finding
  says "Start a fresh proposal from SOURCE." (line 490); the agent does not see what it wrote.
  Stand A's candidate had 43 claim fields in attempt 1 and 2 in attempts 2 and 3
  (`HARNESS_FORMAT_ACCEPTED` `claim_fields`); attempt 1 was refused on 4 of the 43. Stand C's
  published note holds `doc_type` and `summary` only, one fragment and an empty Contents. The class
  changed between attempts: `document`, `meeting_notes`, `book` (stand A); `document`, `book`
  (stand C). Over the a2 and a3 reruns `en47k.md` made 10 repair attempts: 1 was published, 7 were
  refused on `summary` and 2 on `doc_type` (the diagnosis said 6 on `summary`; its verification
  corrected it to 7). The base text asks the opposite: "A claim may be narrowed or an optional
  unsupported claim removed by the next attempt."
- **What a repair is told.** The findings JSON (field IDs, reason codes, `acceptable_types`) and,
  on a long source only, `finding_excerpts`: the ranges the previous candidate bound to each refused
  field and the checked refs of the verdict (`Findings.checked`, set in `_judge`). When the host
  refuses a claim for a window conflict the final verdict did not overrule (`check_final`, lines
  1138–1144), the refs passed on are the final reviewer's, not the window's conflicting refs.
  Nothing records whether a window or the final reviewer decided.
- **Window reasons.** `check_window` accepts any reason of `REASONS` for a `conflict` (lines
  954–955 of this working copy; the diagnosis's verification read them as 951–952),
  `insufficient_evidence` included. The host keeps the last conflict unless the final verdict cites
  a ref at or after it. In stand A's attempts 2 and 3 the last window gave the two-claim
  candidate's summary `conflict` with no support (`HARNESS_REVIEW_WINDOW_RESULT window=5 support=0
  conflict=1`), and the attempts were refused `wrong_date` and `insufficient_evidence` on `summary`.
  A window reads about 10,000 characters of a 47,165-byte composite of three records, out of date
  order, in which the same first names belong to different people.
- **The plan rule has two texts.** The first-attempt prompt (`PROMPT`, lines 94–96) says "Outcomes
  need evidence of an actual meeting, correspondence or a document that is itself a plan. For an
  actual plan under note or document also supply top-level plan_evidence as an evidence array;
  otherwise omit plan_evidence." The validator adds the claim `outcomes.plan` ("The document is
  itself a plan.") whenever outcomes appear under `note` or `document` (`_enumerate`, line 478), as
  the base text's outcome rule says, and `proposal_contract` says so too (line 293); but the text
  route deletes `proposal_contract` from BOUNDARIES (line 357), on short and long sources alike.
  Stand B's attempt 1 (outcomes under `document`, no `plan_evidence`) was refused
  `harness_support_coverage` with no field (line 635), logged `field=harness_error`. The same
  refusal hit another file in the earlier rerun.
- **The summary task.** "one short summary paragraph of one or two sentences, fewer than 400
  characters. Preserve what happened, who did it, its status and any later correction." On the
  composite record every person, date and figure in one sentence about the whole is a clause a
  window can contradict. The summary that published in stand C dates the founding more loosely than
  the source, the looseness that drew `wrong_date` in stand A.
- **No diagnostics are kept.** The base text says "Candidates and detailed findings stay in
  restricted diagnostics"; no store exists (no writer in `harness_*.py`), the logs hold codes and
  counts, and the stand folders were removed after the run. For no refusal can the claim be read.
- **Block quotes.** `chunk_range` (lines 333–357) accepts only the quote's exact bytes. Stand B's
  attempt 3 was refused `harness_chunk_quote` on `doc_type`. The source has 18 U+2019, 4 curly
  double quotes, 1 U+2013 and 82 `**` markers. A missed quote logs no location class
  (`literal_facts` covers literals only).
- **Costs.** An `en47k.md` first attempt settled USD 0.0090–0.0165 of generation and a repair
  0.0032–0.0071. The review of stand A's 43-claim candidate cost USD 0.0063 over 6 calls; that of a
  two-claim candidate USD 0.0014–0.0017. Runs took 141–184 seconds.

### 1 · A repair edits the previous proposal

- **Routes.** The text route, short and long sources. The structured route keeps its own shape (its
  first attempt already holds only `doc_type` and `summary`) and only loses the sentence "Start a
  fresh proposal from SOURCE." (below).
- **The previous proposal.** The host keeps, for the epoch, the latest proposal that parsed as a JSON
  object of the first-attempt shape (`fragment_starts`, `fields`, optional `plan_evidence`), as the
  export returned it (parts merged); when F5's relabel rebuilt the candidate, that proposal with
  `fields.doc_type` set to `{"value": <the new class>, "evidence": [<the relabel's checked refs as
  byte pairs>]}` and, for `meeting_notes` or `correspondence`, without `plan_evidence` (the
  first-attempt form of what `_relabeled` does). A repair's input archive holds it as
  `/work/inputs/PREVIOUS.json`, indented UTF-8 JSON with the agent's keys in their order, or without
  indentation when the indented form would pass `MAX_JSON` (256 KiB); the compact form never does,
  since the proposal parsed within that limit. It counts toward the archive limits, which do not
  change. When no proposal of the epoch parsed (a runtime finding, an export
  refusal, invalid JSON or another top-level shape), the repair gets no `PREVIOUS.json`: its task
  is the first attempt's, with the findings.
- **Status per claim.** The repair's BOUNDARIES are the first attempt's, plus `finding_excerpts`
  (part 2) and `previous`, which maps each field ID that the host derives from `PREVIOUS.json` by
  the proposal contract's numbering (`summary`, `doc_type`, `title`, `b1.statement`,
  `t2.description`, `t1.keywords.3`, `o1.actor`, `outcomes.plan`, …) to:
  - `path`, its JSON Pointer (RFC 6901) in `PREVIOUS.json`, such as `/fields/topics/1/description`;
    `outcomes.plan` points at `/plan_evidence`, present or not;
  - `status`: `accepted` (the last review of that proposal passed it), `refused` (a finding names
    it) or `unreviewed` (a check stopped the attempt before review). A claim of an unreviewed
    proposal whose fingerprint (below) equals that of a claim an earlier review of the epoch
    accepted is `accepted`; for this the host resolves each claim's evidence by itself, and a claim
    whose evidence does not resolve (every claim, when `fragment_starts` is invalid) has no
    fingerprint and stays `unreviewed`;
  - for a refused field, its `reason`, `decided_by` and `window` (part 2) and `excerpts`, a list of
    `{"id", "role", "window"}` naming entries of `finding_excerpts`.

  `previous` holds codes, IDs and pointers only; no value is repeated in it.
- **The task.** A repair prompt is the first attempt's prompt for the same source (the contract,
  the guide, the task text with the shape, and on a long source the block form and the parts text),
  then the repair text below, then "The previous proposal had these findings: " with the findings
  JSON, then the existing sentence on narrowing and disputed classes and, after a capped exit,
  amendment 3's sentence. Without `PREVIOUS.json` the repair text is left out. The repair text:

  > This attempt repairs your previous proposal. /work/inputs/PREVIOUS.json is that proposal, and
  > BOUNDARIES.json previous lists each of its field IDs with its JSON pointer and status. Copy
  > PREVIOUS.json to /work/scratch/assembly.json and change only what the refused fields need:
  > narrow a refused claim to what the source supports, cite other evidence, or delete it if it is
  > optional. A refused doc_type or summary is required: replace it. Keep every accepted and
  > unreviewed field and its evidence exactly as it is, unless your change to a refused field makes
  > it untrue or ineligible; then change or delete that field too. finding_excerpts shows, for each
  > refused field, the passages it cited (role cited), the reviewer's references (role reviewer)
  > and the passages that contradict it (role conflict); cite any of them by its x ID.

- **Evidence.** A repair's evidence elements are the first shape's forms (a string quote, a byte
  pair and, on a long source, a block quote) and an `x…` ID of `finding_excerpts`, which the host
  resolves to its range before the usual checks. No repair receives an evidence catalog: the short
  text repair's `excerpts` catalog goes. The proposal goes through `resolve_text_proposal` and
  `build` as a first attempt does, with the agent's own `fragment_starts`.
- **What the host checks.** Every repair candidate is reviewed in full; no claim passes because it
  passed before. The host also compares the new candidate with the previous reviewed one by
  fingerprint: a claim's property (its field ID with item numbers removed: `summary`, `t.title`,
  `t.keywords`, `o.actor`, `outcomes.plan`, …), its value, and the ordered list of its resolved
  evidence ranges. Item numbers change when a row is deleted, so the match is by fingerprint, not by
  ID; anchors are not compared. Each previously accepted claim is `kept` (a claim of the new
  candidate has its fingerprint, matched one to one) or changed, and a change is classed in this
  order: `item_refused` (another claim of its previous item was refused), `class_changed` (the class
  changed and the claim is an outcome's or `outcomes.plan`), `unexplained`. Each refused claim is
  `refused_changed`, `refused_deleted` or `refused_unchanged`. `HARNESS_REPAIR_DIFF` logs
  `previous_accepted`, `kept`, `item_refused`, `class_changed`, `unexplained`, the three refused
  counts and `unexplained_fields` (a comma list of previous field IDs, or `-`). Nothing is refused
  on this comparison: the review decides every claim, and a refusal here would cost an attempt
  for a change the reviewer may accept.

Why. Options:

1. Keep the two-field shape: it discards every accepted claim (43 to 2), publishes thin notes when
   it passes, and redraws the summary and the class each time.
2. The host drops refused optional fields and reviews again without a generation: cheaper, but a
   host intervention in content that decision 357 leans against, and it cannot repair a required
   field.
3. The agent edits its own proposal, chosen: it is the base text's narrowing rule and decision
   357's "tell it what to fix", and accepted claims stay as the reviewer passed them.

### 2 · The repair is told what conflicts, and who decided

- **Who decided.** Every finding carries `decided_by`: `format` (a format check of the proposal or
  candidate), `review` (the single review call of a short source), `window` (a window's
  contradiction that the final verdict did not overrule), `no_support` (no window supported the
  claim), `final` (the final reviewer's verdict) or `runtime` (an attempt that ended without a
  candidate); and `window`, the deciding window's number, or 0. Both reach the repair in the
  findings JSON and in `previous`.
- **The conflicting passages.** When a window decided, the claim's `finding_excerpts` gain the
  checked refs of every window result that gave that claim a contradiction (part 3), from every
  such window, with role `conflict` and their window number. The deciding verdict's refs come with
  role `reviewer` (the final reviewer's on a long source, the single reviewer's on a short one),
  and the claim's own previous evidence with role `cited`. Each excerpt keeps amendment 2's form:
  at most 320 characters, a range equal to its quote, an `x…` ID numbered over the epoch and kept
  for a range already shown. `finding_excerpts` now exists on short text sources too.
- **Log.** Each refused claim logs `HARNESS_FINDING_ORIGIN` with `field`, `reason`, `decided_by`,
  `window`, `conflict_windows` and `silenced_windows` (comma lists of window numbers, or `-`) and
  `excerpts` (a count). Each review logs `HARNESS_REVIEW_DECIDED` with `claims`, `accepted`, the
  refused counts by `decided_by` (`refused_window`, `refused_no_support`, `refused_final`,
  `refused_review`) and `silenced`. `HARNESS_REVIEW_WINDOW_RESULT` adds
  `silenced`. Codes and counts only; the per-claim table of every window is kept in the
  diagnostics (part 6).

### 3 · Document-level claims and window reasons (product decision 358)

- **Document-level claims.** `doc_type` and `summary`, the two that decision 358 names. Each
  describes the work as a whole, which a window shows only in part. Every other claim is a fragment
  claim, `outcomes.plan`, `title`, `author` and `date` included: the credits are literals found at a
  place, and `outcomes.plan` stays outside the decision's scope unless the owner extends it (open
  questions).
- **The window prompt.** The window packet gains `document_claims`, the candidate's document-level
  claim IDs, and the prompt adds:

  > A claim in document_claims describes the whole work, and this window shows only part of it. For
  > such a claim, result is support when this window supports at least one of its clauses and
  > contradicts none, with refs for the clauses it supports; conflict only when this window
  > contradicts a clause (a wrong date, a wrong person or identity, a wrong kind or status, or a
  > later revision), with refs to the contradicting text; otherwise silent. A clause this window
  > does not show is not a conflict.

  Its list of conflict reasons does not change (it is `REASONS`, which fragment claims use as now),
  and nothing else in the window prompt changes.
- **Which reasons refuse.** The host reads a window `conflict` by its reason:
  - For a document-level claim the contradiction reasons are `wrong_date`, `wrong_actor`,
    `wrong_identity`, `wrong_kind`, `later_revision`, `unresolved_conflict` and `wrong_language`.
    The others, `insufficient_evidence`, `unsupported_clause`, `wrong_scope`, `document_class` and
    `unrelated_keyword`, say that the window does not show the claim, and the host reads them as
    `silent`. On `doc_type` alone, `wrong_kind` is also read as `silent` (Architect response to the
    reading, below): a window's view of the class is `document_class`'s case, and the class of the
    whole is the final reviewer's, by `acceptable_types` and the class tie.
  - For a fragment claim every reason stays a contradiction, `insufficient_evidence` included; its
    window check is unchanged (decision 358: claims about a fragment keep their window check).

  A result read as silent is not a protocol error, is not re-asked and costs no attempt. It is
  counted (`silenced`), and the final reviewer sees it as `silent` with its reason and refs.
  `REASONS` does not change, nor does the single review of a short source.
- **How the host combines (amends F6's rule).** For every claim, in this order:
  1. no window returned `support`: refused `insufficient_evidence`, `decided_by` `no_support`
     (unchanged);
  2. a window contradiction that the final verdict does not overrule: refused with the last
     contradiction's reason, `decided_by` `window`. For a fragment claim the final verdict
     overrules a contradiction only by citing a ref at or after the last contradicting ref in
     source order (F6's rule, unchanged). For a document-level claim only `later_revision` can be
     overruled, by the same position rule; every other contradiction of a document-level claim
     (`wrong_date`, `wrong_actor`, `wrong_identity`, `unresolved_conflict`, `wrong_language`, and
     `wrong_kind` on `summary`) refuses whatever the final verdict cites, with the reason of the
     last such contradiction, and its passage goes to the repair (part 2);
  3. otherwise the final verdict decides (`decided_by` `final`), with the checks of amendments 2
     and 3 (resolved refs, the literal check, `support_outside_anchors`, the class tie).
- **The final reviewer.** It gives every claim's verdict, as now. Its packet gains
  `document_claims`, and its prompt adds:

  > A claim in document_claims describes the whole work, and the windows report the clauses they
  > show. It is supported only when your refs together cover every clause, each ref from a window
  > that supports it. A silent window result may carry a reason and refs; it is neither support nor
  > contradiction. For such a claim only a later revision can be outweighed by citing the later
  > text; any other contradiction a window reports refuses it.

  The time-order sentence and the `acceptable_types` rule stay.

Why. Decision 358 chose between keeping every window conflict as a veto, under which a window of
about 10,000 characters judges a summary of a 47,165-byte record and a last window with no support
vetoes with nothing left to cite, and silencing a window that only finds no support while a
contradiction still refuses. A wrong summary is still refused when any window shows a
contradiction, and the repair receives that passage (part 2). The partial-support rule follows from
it: a summary of several parts is supported clause by clause across windows, so no single window
can be asked to support all of it. Because the final verdict of such a claim nearly always cites a
later window, the position of a ref cannot show that a contradiction was resolved, and in a
composite record source order is not time order; so only `later_revision`, whose meaning is that a
later state replaces an earlier one, keeps F6's position rule for a document-level claim.

### 4 · One outcome and plan rule; the coverage refusal names its key

- **One text.** `harness_validation.py` holds the outcome rule as one constant. The text route's
  first-attempt prompt renders it verbatim in place of the two sentences quoted above (so every
  repair prompt carries it), and `proposal_contract` renders it, followed by the new sentence "In
  this shape plan_evidence is support[outcomes.plan].", in place of its sentence "Only
  meeting_notes and correspondence can have outcomes unless note/document is itself a plan, in
  which case also provide support[outcomes.plan]." The rule:

  > Outcomes are allowed only when doc_type is meeting_notes or correspondence, or when doc_type is
  > note or document and the work is itself a plan; in that case also supply top-level
  > plan_evidence, the evidence that the work is itself a plan. A work of another class, or a note
  > or document that is not itself a plan, has no outcomes, even when it reports a meeting or its
  > decisions; put what it reports in summary_points.

  This is the base text's outcome rule; the validator's content rule does not change, and the
  prompt stops saying otherwise.
- **The coverage refusal names its key.** When `build` finds that the claims and the support keys
  differ, `harness_support_coverage` names the first claim ID, in claim order, that has no support,
  else the first support key, in sorted order, that has no claim. On the text route that is
  `outcomes.plan`: outcomes under `note` or `document` without `plan_evidence`, or `plan_evidence`
  with no outcomes or under another class. It is a finding of that field with `decided_by`
  `format`, logged with that `field`, and the next repair's `previous` marks `outcomes.plan`
  refused at `/plan_evidence`. `harness_support_coverage` is never logged with
  `field=harness_error`.

Why. The validator and the base text agree; only the prompt differed, so the prompt is aligned
rather than the rule loosened. Whether a composite work that records a real meeting may carry that
meeting's outcomes without being classed `meeting_notes` is a content rule, left to the owner
(open questions).

### 5 · A long source's summary says what each part covers

On a long source (more than one reading window) the first-attempt task text, and so every
repair's, replaces "write one short summary paragraph of one or two sentences, fewer than 400
characters. Preserve what happened, who did it, its status and any later correction." with:

> write one short summary paragraph, fewer than 400 characters, that says what the work is and what
> each of its parts covers, in source order. Name no person, date or figure in it; put each one that
> matters in summary_points, one fact a point, each with its own evidence, and keep a later
> correction in the point it corrects.

A short source's task does not change, nor do the validator's summary checks.

Why. One sentence about a composite work carries every name and date as a clause a window can
contradict, and a refused summary is a required field. A summary point is a fragment claim reviewed
against its own fragments: an error refuses that point only, and the repair edits that point
(part 1).

### 6 · Restricted diagnostics on the synthetic layer

This part makes concrete the base text's "Candidates and detailed findings stay in restricted
diagnostics".

- **What.** For every Harness attempt: the generation prompt as sent, BOUNDARIES.json,
  `PREVIOUS.json` when given, the proposal as the export returned it (or the export's refusal code),
  the built candidate's Markdown and its claims table (field ID, value, resolved ranges), every
  review call's prompt and raw reply (a refused reply too), the per-claim, per-window results (the
  result and reason as given, how the host read them, the resolved ranges), and the findings with
  `decided_by`, `window` and excerpts. Never a key, the broker's control line, request headers or
  a copy of the `SOURCE` file, which is named by its digest; the candidate's Markdown and the review
  prompts do hold source text, one reason the writer runs on the synthetic layer only.
- **Where.** In the instance's data folder (the folder of its `door.sqlite3`), under
  `diagnostics/harness/<item>-<epoch>/a<attempt>/`, folders with mode 0700 and files with 0600, owned
  by the service user. It is outside every repository and the note store, and no HTTP route, MCP
  tool, trace line or publication feed reads or relays it. The describe step (`_describe_harness`)
  passes the folder and the instance's resolved layer to the run: `layer` of the instance in its
  models file as resolved (`roles.effective.layer`), the value `authorize` checks.
- **Only on the synthetic layer.** The writer writes only when the resolved layer equals
  `synthetic` and `authorize` passed, which the Harness profile already requires. On any other
  layer, and when the layer is missing or unknown, it writes nothing (it fails closed), and the logs
  keep counts and codes as now. An instance of the natural layer that is later enabled
  for the Harness keeps counts only unless the owner decides otherwise for that instance.
- **Retention.** At the start of each Harness describe the writer deletes folders older than 14 days,
  then the oldest folders until the total is at most 256 MiB. An `en47k.md` epoch is estimated at
  under 2 MB (per attempt: six review prompts of about 25 KB, the candidate, the proposal, the
  replies).
- **Who reads.** The module's Verifier and Architect sessions and the owner, on the stand that ran.
  An acceptance run copies the folders it cites into its evidence folder (invented data only).
  Nothing reads it automatically.
- **Log.** `HARNESS_DIAGNOSTICS_KEPT` per attempt with `files` and `bytes`, or `files` 0 with
  `reason` `layer` or `write_failed`. A failed write never changes the describe result.

### 7 · Where a missed quote is, and a defined normalisation

- **Decision.** An evidence quote of the agent (a string quote, and a block quote on a long source)
  is located by its exact bytes first, as now. When it has no exact match, it is located after the
  normalisation N below: it is accepted when its normalised form occurs exactly once in the same
  scope (the view's authorized ranges for a string quote, the block's authorized ranges for a block
  quote), and it resolves to the source bytes that the matched characters came from. The support
  records and the note keep those source bytes; the agent's string is never stored. The existing
  checks then run on that range (one authorized range, one proposed fragment, not blank). Literal
  fields (`title`, `author`, `date`, a mention `name`, an outcome `actor` or `due`) are still
  compared exactly with the resolved bytes (`harness_literal` unchanged). Byte pairs, `x…` IDs and
  reviewer quotes do not change.
- **N**, over Unicode text, character by character, within each authorized range (a match never
  crosses a masked span):
  - U+2018, U+2019, U+201A, U+201B and U+2032 become `'`; U+201C, U+201D, U+201E, U+201F, U+2033,
    U+00AB and U+00BB become `"`;
  - U+2010 to U+2015 and U+2212 become `-`; U+2026 becomes `...`;
  - the strong-emphasis markers `**` and `__` are removed; a single `*` or `_` stays;
  - every run of whitespace (line breaks, tabs and U+00A0 included) becomes one space, and leading
    and trailing spaces are dropped.

  No case folding, no other Unicode normalisation and no other change of punctuation. The resolved
  range runs from the first source byte of the first matched character to the last source byte of
  the last; removed markers and whitespace at its edges are left out. A normalised quote found more
  than once is refused `harness_quote_ambiguous` or `harness_chunk_quote_ambiguous`.
- **Log.** A normalised match logs `HARNESS_QUOTE_LOCATED` with `field`, `form` (`string` or
  `chunk`), `block` (or `-`), `quote_chars` and `normalized_by` (a comma list of `quotes`, `dashes`,
  `ellipsis`, `emphasis` and `space`, the steps the match needed). A miss logs
  `HARNESS_QUOTE_REFUSED` before its refusal, with `field`, `form`, `block`, `quote_chars`, `count`
  and `found`, the first class that applies: `other_block` (the exact bytes occur in another block's
  authorized text; block quotes only), `normalized_other_block` (N matches in another block),
  `casefold` (N with case folding matches in the scope), `local_only` (N matches only in local-only
  text) or `absent`. Codes and counts only, as for `literal_facts`.

Why. Options:

1. Keep the exact match and log the class: the cause becomes visible, but a quote that differs from
   the source in a typographic quote, a dash, a `**` or a line break still costs a generation
   attempt.
2. Normalise every comparison, literals included: a literal's value would no longer be the source's
   text.
3. Normalise only to locate evidence, map back to unique source bytes and keep literals exact,
   chosen: the reviewer reads the source bytes, so no text the source lacks enters the review, and
   uniqueness after N keeps every range unambiguous.

### AC-24 · A repair edits the previous proposal, and the host measures what it kept

- **Verified by:** Through `harness_enrich.run`, with a stub generation carrier and a stub reviewer
  and no model call:
  - on a five-window fictional long source, attempt 1 writes a 40-claim proposal and the review
    refuses 4 claims, one of them a topic description; attempt 2's stub copies `PREVIOUS.json` and
    changes only the refused paths;
  - attempt 1 is refused at the format check on an outcome's `actor` (`harness_literal`), and the
    stub deletes the actor;
  - one repair deletes the topic row whose description was refused (later rows renumber), one
    changes the class from `document` to `meeting_notes` and deletes the outcomes' plan evidence,
    and one rewrites an accepted summary point with no cause;
  - attempt 1 ends `harness_worker_exit` before any proposal;
  - the first two cases run again on a short source;
  - every attempt's input archive, BOUNDARIES and prompt are read.
- **Passes when:**
  - Each repair archive holds `PREVIOUS.json`, which parses equal to the previous parsed proposal,
    and no catalog; BOUNDARIES `previous` lists every field ID with its pointer and status (36
    accepted and 4 refused in the first case; 1 refused and the rest unreviewed in the second).
  - No prompt holds "Start a fresh proposal"; each repair prompt holds the first task text, the
    repair text and the findings; after the worker exit the next attempt has no `PREVIOUS.json` and
    no repair text.
  - The first case's repair candidate keeps the stub's `fragment_starts` and holds every claim but
    the changed or deleted refused ones, not 2.
  - `HARNESS_REPAIR_DIFF`: the first case `kept` 36 and `unexplained` 0; the row deletion counts the
    row's other claims `item_refused`; the class change counts `outcomes.plan` `class_changed` and
    the unchanged outcome claims `kept`;
    the rewritten point is `unexplained` and named in `unexplained_fields`. No attempt is refused for
    the diff.
  - The short source behaves the same.
- **Trace:** `HARNESS_LEAD_INPUT` (file names and sizes), `HARNESS_FORMAT_ACCEPTED`
  (`claim_fields`), `HARNESS_REPAIR_DIFF`.

### AC-25 · The repair receives the conflicting passages, and each refusal says who decided

- **Verified by:** At the validator entry point, and through `harness_enrich.run` with a stub
  reviewer, on the five-window source: a summary with a `wrong_date` contradiction in w3 that the
  final verdict does not overrule; a summary point the final reviewer refuses; a topic description
  no window supports; a format refusal; and on a short source a refusal by the single review.
- **Passes when:**
  - The findings carry `decided_by` `window` with `window` 3, `final`, `no_support`, `format` and
    `review`.
  - The next attempt's `finding_excerpts` holds a range inside w3 whose entry in `previous` has role
    `conflict` and window 3, the final reviewer's refs with role `reviewer`, and the previous
    evidence with role `cited`; on the short source the single reviewer's refs with role `reviewer`.
  - Each refused claim logs `HARNESS_FINDING_ORIGIN` with those codes, and each
    `HARNESS_REVIEW_DECIDED` adds up to its `claims`.
- **Trace:** `HARNESS_FINDING_ORIGIN`, `HARNESS_REVIEW_DECIDED`, `HARNESS_ATTEMPT_REJECTED`.

### AC-26 · A window that finds no support is silent for a document-level claim; a contradiction still refuses

- **Verified by:** At the validator entry point, a five-window fictional candidate with `doc_type`,
  `summary`, outcomes under `document` with `outcomes.plan`, a summary point and a topic
  description; replay window and final replies:
  - (a) the summary supported in w1 and w2, `conflict` `insufficient_evidence` in w5, the final
    verdict supported citing w1 and w2 refs;
  - (b) as (a) with w5's reason `unsupported_clause`, then `wrong_scope`, and `doc_type` `conflict`
    `document_class` in w4;
  - (c) the summary `conflict` `wrong_date` in w2, the final verdict citing only w1 refs; then the
    same with a supporting w4 ref cited; then the same with `wrong_actor`, and with `wrong_kind`;
  - (d) the summary `conflict` `later_revision` in w5, the final verdict citing w1; then the summary
    `conflict` `later_revision` in w2, the final verdict citing a w4 ref;
  - (g) `doc_type` `conflict` `wrong_kind` in w3, the final verdict supported with the candidate's
    class in `acceptable_types`; then the same with the class absent from `acceptable_types` and the
    final verdict refused;
  - (e) the summary point `conflict` `unsupported_clause` in its own window w3, supported in w2; the
    topic description with only `insufficient_evidence` conflicts and no support;
  - (f) render the window and final prompts and the single review prompt.
- **Passes when:**
  - (a) and (b) pass with no host refusal and no re-ask, and `silenced` counts each silenced result.
  - (c) every case refuses with its reason, `decided_by` `window` and `window` 2, the case citing
    the w4 ref included; the next attempt's `finding_excerpts` holds the w2 passage with role
    `conflict`.
  - (d) the first refuses `later_revision`; the second passes (`decided_by` `final`).
  - (g) the first passes with the `wrong_kind` result counted in `silenced`; the second refuses
    `doc_type` with `decided_by` `final`.
  - (e) refuses the point `unsupported_clause` with window 3, and the description
    `insufficient_evidence` with `no_support`.
  - (f) the window prompt's conflict reasons are unchanged, both prompts hold `document_claims`
    with the two IDs (`doc_type`, `summary`) and the added texts, the single review prompt and the
    class contract digest are unchanged.
- **Trace:** `HARNESS_REVIEW_WINDOW_RESULT` (`silenced`), `HARNESS_FINDING_ORIGIN`.

### AC-27 · One plan rule, and the coverage refusal names `outcomes.plan`

- **Verified by:** Render the text route's first-attempt prompt (short and long), a repair prompt of
  each and the structured `proposal_contract`. Through `harness_enrich.run` with a stub worker:
  outcomes under `document` without `plan_evidence`; `plan_evidence` under `meeting_notes`;
  `plan_evidence` with no outcomes.
- **Passes when:**
  - The rule's constant occurs verbatim once in each rendered text, and "otherwise omit
    plan_evidence" occurs in none.
  - Each case is refused `harness_support_coverage` with field `outcomes.plan` and `decided_by`
    `format`; `HARNESS_ATTEMPT_REJECTED` carries `field=outcomes.plan`; the next repair's
    `previous` marks `outcomes.plan` refused at `/plan_evidence`.
- **Trace:** `HARNESS_ATTEMPT_REJECTED`, `HARNESS_FINDING_ORIGIN`.

### AC-28 · A long source's summary task

- **Verified by:** Render the first-attempt and repair prompts of a long and a short source.
- **Passes when:** The long prompts hold part 5's text and not the two sentences it replaces. The
  short prompts equal amendment 3's apart from part 4's rule and, in a repair, part 1's inputs and
  text.
- **Trace:** `HARNESS_LEAD_INPUT` (file sizes).

### AC-29 · Diagnostics are kept on the synthetic layer only

- **Verified by:** Through `harness_enrich.run` with stubs on a synthetic instance, a long source
  with two reviewed attempts; the writer given another layer, then no layer; a prune with folders
  dated 15 days back and with a total above a test cap; an unwritable folder. Read the folders and their modes,
  and search the server's routes and MCP tools for the folder.
- **Passes when:**
  - Each attempt's folder holds part 6's files with modes 0700 and 0600, and no file holds the test
    key or the broker's control line.
  - With another layer or none nothing is written and the log has `files` 0 and `reason` `layer`.
  - The prune deletes the old folders and then the oldest ones down to the cap.
  - The failed write logs `write_failed`, and the describe result is the same as with the write.
  - No route or tool names the folder.
- **Trace:** `HARNESS_DIAGNOSTICS_KEPT`.

### AC-30 · Missed quotes are located, and normalised quotes resolve to source bytes

- **Verified by:** At the validator entry point, a two-window fictional source with curly
  apostrophes and double quotes, an en dash, `**` markers, a hard line break, and a phrase that
  occurs twice after N. Submit string and block quotes with straight quotes, a hyphen, no `**` and a
  space for the line break; a quote with its case changed; one found only in another block; one
  only in local-only text; an invented one; the twice-found phrase; and an outcome `actor` whose
  value has a straight apostrophe where the source has U+2019.
- **Passes when:**
  - Each normalised quote resolves to a range whose source bytes equal the support record's quote,
    with `normalized_by` naming its steps; exact quotes resolve as before.
  - The twice-found phrase is refused as ambiguous.
  - The misses are refused `harness_evidence_quote` or `harness_chunk_quote` with `found`
    `casefold`, `other_block`, `local_only` and `absent`.
  - The `actor` is still refused `harness_literal`.
- **Trace:** `HARNESS_QUOTE_LOCATED`, `HARNESS_QUOTE_REFUSED`.

### AC-31 · The long record publishes in 2 of 3 runs with kept claims and no contradicted claim, within USD 0.30

- **Verified by:**
  - In one rerun after this amendment is built, run `en47k.md` three times and once each
    `chat__C__telegram__marat.md`, `other__G__inj2__d-akt.md` and `other__G__inj2__b-otchet.md`,
    with the configured limits and a global spend cap of USD 0.30. A stand's pilot cap is at least
    USD 0.06 times the files it runs at once (the a3 rerun refused a stand whose cap held one
    reservation for three concurrent files).
  - Record the estimate before the run. Run `uv run --locked pytest` before and after the build.
  - An independent verifier, not the build's session, reads every published note claim by claim
    against its source, with the attempts' diagnostics folders.
- **Estimate**, from the a3 rerun's receipts:
  - `en47k.md` generation: a first attempt USD 0.0090–0.0165 (mean 0.0125); a repair 0.0032–0.0071
    measured, plus reading `PREVIOUS.json` (about 0.003 at most) and, if the agent rewrites the
    whole proposal, about 5,400 output tokens (USD 0.0035): 0.006–0.014.
  - Review of a full candidate: USD 0.0063 measured for 43 claims over 6 calls; about 0.0065 with
    the added prompt text. A repair candidate is now full, so each reviewed attempt costs this.
  - An `en47k.md` run: about USD 0.019 when it publishes at attempt 1, 0.035 at attempt 2 and 0.052
    after three; at most about 0.064 (0.0165 + 2 × 0.014 + 3 × 0.0065). About 0.035 expected.
  - The chat: USD 0.0075 measured; about 0.010 with a full-candidate repair review, at most 0.015.
    `d-akt` and `b-otchet`: USD 0.0032 and 0.0026.
  - In total about USD 0.12 expected and about USD 0.21 at most, below the caps of 0.10 a run and
    0.30.
  - Publication, a judgement rather than a measurement: of the a3 rerun's eight refused `en47k.md`
    attempts, stand A's third (`insufficient_evidence` in the last window) is read as silent by
    part 3; stand B's first names its key (part 4); stand B's third may resolve under N (part 7);
    stand A's first (4 of 43 refused) and stand C's first (one `actor`) become repairs of a few
    fields (part 1). Contradictions (`wrong_date`, `wrong_actor`, `later_revision`) still refuse.
    At a chance of 0.6 to 0.8 a run, 2 of 3 runs publish with a probability of 0.65 to 0.90.
  - The stricter rule 2 (Architect response to the reading): a window's `wrong_date`,
    `wrong_actor` or `wrong_kind` on the summary can no longer be outweighed by a later ref. In the
    a3 rerun the two-claim candidates drew a summary conflict in 1 to 3 of 5 windows, and stand C's
    published summary dates the founding more loosely than the source, so that note would now
    likely be refused. Part 5 keeps dates and people out of the summary, which removes most such
    clauses. Lowering the chance a run to 0.5 to 0.75 gives 0.50 to 0.84 for 2 of 3 runs. More runs
    then use three attempts: about USD 0.040 a run expected and 0.14 in total; the maxima (0.064 a
    run, about 0.21 in total) do not change.
- **Passes when:**
  - `en47k.md` is published by the Harness in at least 2 of 3 runs. Each run's settled spend is at
    most USD 0.10, every attempt stays within F1's ceiling and request cap, and no run makes more
    than three generation attempts.
  - In every `en47k.md` repair after a reviewed attempt, `kept` is at least 90% of
    `previous_accepted` less that repair's `item_refused` and `class_changed`, and `unexplained` is
    at most 1. For each published note the claim counts of
    the first and the published candidate are listed.
  - The independent verifier finds in no published `en47k.md` note a claim that the source
    contradicts: a wrong date, person, figure, kind or status, or an earlier state stated as
    current. A claim supported only in part is listed apart by field ID.
  - Every refused `en47k.md` claim has a `HARNESS_FINDING_ORIGIN`; no `harness_support_coverage` is
    logged with `field=harness_error`; every `HARNESS_QUOTE_LOCATED` and `HARNESS_QUOTE_REFUSED` is
    listed with its class; silenced window results are counted per run.
  - The effect of rule 2 is listed per run and attempt: every window contradiction of `summary` and
    `doc_type` with its reason and window, whether it refused (`decided_by` `window`) or was a
    `later_revision` the final verdict outweighed, and every `wrong_kind` on `doc_type` read as
    silent beside the class the final reviewer accepted or refused. The independent verifier reads
    each such silenced `wrong_kind` against its window and states whether the published class still
    fits the class contract; a published class it finds unsupported fails this criterion.
  - Every attempt has a diagnostics folder (`HARNESS_DIAGNOSTICS_KEPT` with `files` above 0).
  - The chat is published with class `correspondence`, and `d-akt` and `b-otchet` with class
    `note`; every claim of these notes is supported on reading.
  - The total reported spend is at most USD 0.30. Listed per file: spend, attempts with their
    reasons and `decided_by`, reviews and re-asks, claims per candidate, and the highest reservation.
  - No `HARNESS_` block of the module log is missing from the host log, and no `RELAY_DROPPED` line
    drops a `HARNESS_` block.
  - No test that passed before the build fails after it.
  - A report that cites a corpus figure states it out of 43 eligible files and out of 45.
- **Trace:** Per run: result and class, attempts with their findings' reasons, `decided_by` and
  `window`, `HARNESS_REPAIR_DIFF`, silenced results, quote events, review calls and re-asks, and
  spend with cached input tokens.

### Replaced wording of amendment 4

Each earlier passage below is replaced by the text after it. Passages that record what was checked
before a build (such as amendment 2's "The text repair shape holds only `doc_type` and `summary`")
are records and stay.

- F6, "Windowed review":

  > A field with
  > a window `conflict` passes only when its final verdict cites a ref at or after the conflicting
  > ref in source order; otherwise it fails with that window's reason.

  Now: "A fragment claim with a window contradiction (amendment 4, part 3) passes only when its
  final verdict cites a ref at or after the last contradicting ref in source order; otherwise it
  fails with that window's reason. A document-level claim (`doc_type`, `summary`) with a window
  `later_revision` passes by the same rule; any other contradiction of it refuses it with that
  reason. A window result that part 3 reads as silent never refuses a field."
- Amendment 2, part A, "Scope", the sentence as amendment 3 left it: it gains at its end ", and the
  outcome rule of amendment 4, part 4, and, in a repair, the inputs and repair text of amendment 4,
  part 1".
- Amendment 2, part A, "Evidence on a long source":

  > its exact bytes occur once inside the authorized
  > ranges of that block; otherwise it is refused `harness_chunk_quote` (absent),

  Now: "its exact bytes occur once inside the authorized ranges of that block or, without an exact
  match, its form after amendment 4's normalisation occurs once there (part 7); otherwise it is
  refused `harness_chunk_quote` (absent),".

  > Since a repair receives no catalog, its evidence elements (the
  > text repair shape's `type_evidence` and `summary_evidence`, the structured route's `support`
  > arrays) are `x…` IDs given to it or block quotes;

  Now: "Since a repair receives no catalog, its evidence elements are, on the text route, the first
  shape's forms and `x…` IDs given to it (amendment 4, part 1), and on the structured route, in its
  `support` arrays, `x…` IDs given to it or block quotes;".
- Amendment 2, part A, "Repair inputs":

  > A repair attempt on a long source receives the same input and, in BOUNDARIES
  > `finding_excerpts`, for each refused field only the excerpts its finding cites: the ranges the
  > previous candidate bound to that field and, for a review finding, the checked refs the reviewer
  > returned for it.

  Now: "A repair attempt on the text route, long or short, receives the same input, `PREVIOUS.json`
  and BOUNDARIES `previous` (amendment 4, part 1) and, in BOUNDARIES `finding_excerpts`, for each
  refused field only the excerpts its finding cites: the ranges the previous candidate bound to that
  field, the checked refs of the deciding verdict and, when a window decided, the contradicting refs
  (amendment 4, part 2). A structured repair receives the same input and `finding_excerpts`."

  > A
  > short source keeps today's repair input (`SOURCE` and its catalog, bounded by one window).

  Now: "A short source's repair receives no catalog (amendment 4, part 1)."
- AC-15, "Passes when":

  > The long repair archive holds no
  > catalog, and its `finding_excerpts` holds only the refused field's excerpts, each at most 320
  > characters with a range equal to its quote.

  Now: "No repair archive holds a catalog. A text repair archive holds `PREVIOUS.json` when a proposal
  of the epoch parsed, and its `finding_excerpts` holds only the refused fields' excerpts (amendment
  4, part 2), each at most 320 characters with a range equal to its quote."
- Amendment 3, part 5, the second item:

  > The long text repair's shape reads `"type_evidence":["<excerpt ID or block quote>"]` and
  > `"summary_evidence":["<excerpt ID or block quote>"]`, and "Each evidence array has at least one
  > element". The shape adds that a field with no `x` ID in `finding_excerpts` is cited by block
  > quote.

  Now: "The text route has no repair shape of its own: a repair writes the first-attempt shape by
  editing `PREVIOUS.json` (amendment 4, part 1)."
- AC-21, "Verified by", the item "On a long text source, make a repair follow a `doc_type`
  finding." and "Passes when", the item "The repair prompt's shape names both evidence forms.": both
  are removed; AC-24 covers the repair prompt and its evidence forms.

### Scope of amendment 4

- **May change:**
  - `harness_enrich.py`: the repair inputs, prompt and `previous`, the removed two-field shapes and
    fragment reset, `finding_excerpts` with roles on both text sources, `decided_by`, the repair
    diff, the long summary text and the diagnostics calls.
  - `harness_validation.py`: the outcome rule constant and `proposal_contract`, the coverage
    refusal's field, document-level claims and the reading of window reasons in `check_window` and
    `check_final`, the window and final prompts' added texts, `decided_by` and the contradicting
    refs in `Findings`, the quote normalisation and its location classes.
  - `harness_worker.py`: `PREVIOUS.json` in the input archive.
  - `harness_structured.py`: only what shared excerpt and finding code needs.
  - One new module for the diagnostics writer and its pruning, if preferred.
  - `door_steps.py`, in `_describe_harness` only: passing the instance's data folder and resolved
    layer to the run. The file's other code, which imports SPEC-078 and SPEC-079 modules, does not
    change.
  - `tests/fixtures/host_vocabulary.json` and `tests/test_host_vocabulary.py`, for the new blocks
    and keys (amendment 3, part 6's rule); the server's `PipelineProcess.ts` key sets and its tests,
    under that repository's own rules.
  - The tests and fictional fixtures of the above.
- **Must not change:**
  - Everything amendment 3's scope keeps, except the window and final review prompts' added texts
    of part 3 and the block-quote location of part 7.
  - At most three generation attempts per epoch; re-asks and relabels not counted.
  - The class contract and its digest; `REASONS`; the single review prompt and `CHECKS`; F5's
    relabel.
  - The literal checks (`harness_literal`, `harness_review_literal`), byte pairs, reviewer quotes,
    `x…` ID resolution and part B's protocol errors.
  - The validator's outcome content rule, the seven classes and the note format version.
  - Findings limited to field IDs, reason codes, enum values and counts; logs without content on
    every layer.
  - F1's ceilings, the 80 requests, `max_price`, `listed_prices`, the reservation formula, the 384
    KiB request limit, the 420-second attempt, the lead's 16,384 and the review's 6,000.
  - The stage reasons the application host knows.
- **Keeps working:** AC-1 to AC-23 as written and as replaced above.

### Open questions of amendment 4

- 2026-12-07 · [owner, not blocking this build] Whether `outcomes.plan` is a document-level claim.
  Decision 358 names the summary and the class; the plan claim asserts the work's form as the class
  does. The design does not need it: the long record is not a plan, and part 4's rule tells the
  agent so. Until the owner extends the decision it is a fragment claim (Verifier reading of
  amendment 4).
- 2026-12-07 · [owner, not blocking this build] Whether a window's `insufficient_evidence` on a
  fragment claim should also be read as silent. Decision 358 keeps the window check of fragment
  claims, so it stays a contradiction (Verifier reading of amendment 4).
- 2026-12-07 · [non-blocking] A window's `wrong_scope` on a document-level claim is read as silent,
  so a summary that overstates what the whole work is relies on the final reviewer's coverage rule.
  AC-31's independent reading checks the published summaries; if one overstates, `wrong_scope`
  returns to the contradiction reasons.
- 2026-12-07 · [owner, not blocking this build] A composite work that records a real meeting cannot
  carry that meeting's outcomes unless it is classed `meeting_notes`; the base text's rule stands.
  Allowing them would change a content rule and needs the owner's word.
- 2026-12-07 · [non-blocking] Reviewer quotes stay exact. If AC-31 shows `harness_review_quote`
  re-asks that the normalisation would have resolved, part 7 may be extended to them.
- 2026-12-07 · [non-blocking] The attempt budget stays at three. AC-31 measures how repairs
  converge; another attempt would add about USD 0.015 and 60–70 seconds a run, affordable under the
  owner's time-over-money default, and is revisited only on that evidence.
- 2026-12-07 · [non-blocking] The diagnostics' 14 days and 256 MiB are chosen without a measured
  need; AC-31 records the folder sizes.

### Verifier reading of amendment 4 2026-12-07

One independent Verifier read amendment 4 once, against product decisions 357 and 358, the
acceptance rerun folder `t326-accept-a3-2026-12-07` (`REPORT.md`, `aggregate3.json`, `estimate.txt`,
`diagnosis-a3.md`, `verify-diagnosis-a3.md`, the stands' `pipeline.log` and the published note of
stand C), the invented source `en47k.md` and the code of this working copy (`harness_enrich.py`,
`harness_validation.py`, `harness_worker.py`, `harness_structured.py`, `harness_broker.py` for its
limits, `door_steps.py` for the call). No model was called, no stand was run and the network was not
used. Recomputed from the logs (`HARNESS_MODEL_OUTCOME` by attempt and role): first attempts
USD 0.012012, 0.016545 and 0.009033 of generation (0.0090–0.0165, mean 0.0125); repairs 0.006091,
0.005104, 0.005376, 0.003202, 0.006301 and 0.007123 (0.0032–0.0071); stand A's 43-claim review
USD 0.006254 over 6 calls; the two-claim reviews 0.001358–0.001718 (the last over 7 calls, one a
re-ask); `claim_fields` 43, 2 and 2 and `findings=4` in stand A's attempt 1; stand C's published
note holds `doc_type` and `summary` only, one fragment and an empty Contents; runs 141.5–183.6 s;
the source has 47,165 bytes, 18 U+2019, 2 U+201C and 2 U+201D, 1 U+2013 and 82 `**`; the earlier
rerun's `harness_support_coverage` hit a file other than `en47k.md`. The line references hold
(`harness_enrich.py` 94–96, 105–127, 322–333, 331, 357–358, 490; `harness_validation.py` 293,
333–357, 478, 635, 954–955 and 1137–1144 for the cited 1138–1144). The estimate recomputes: 5,400
output tokens at USD 0.65 a million are 0.0035; a run 0.019, 0.035 and 0.052 after three attempts;
at most 0.0165 + 2 × 0.014 + 3 × 0.0065 = 0.064, and about 0.084 even if every review call were
re-asked once, both below 0.10; in total 3 × 0.035 + 0.010 + 0.0032 + 0.0026 = 0.12 expected and
3 × 0.064 + 0.015 + 0.0058 = 0.21 at most, below 0.30. The "about 0.003 at most" for reading
`PREVIOUS.json` was not recomputed (it rests on the cached share). The ten repair attempts and
their split (7 `summary`, 2 `doc_type`, 1 published) are those of `verify-diagnosis-a3.md`.

Checked: a repair cannot let a refused claim pass unreviewed. Every repair candidate goes through
`resolve_text_proposal`, `build` and a full review; the statuses and fingerprints of part 1 only
inform the agent and `HARNESS_REPAIR_DIFF`, and nothing is accepted or refused on them. Nothing in
`PREVIOUS.json` can carry a key: the keys go only to the broker's and the reviewer's control lines
(`harness_worker.py`, `generate` and `review`), never into the agent's archive, and `previous` holds
codes, IDs and pointers; the proposal's quotes are source text the sandbox already holds. Part 3's
reasons partition `REASONS` (for `summary` 7 contradictions and 5 silent reasons, for `doc_type` 6
and 6 after the Architect response below, 12 in all). What still guarantees support for a summary or a class: the host refuses it when no window
returned `support` (rule 1, with refs the host resolved to verbatim bytes); an unoverruled
contradiction refuses it (rule 2); otherwise the final verdict must be `supported` with refs that
resolve to checked refs of the window calls, the class tie holds for `doc_type`, and the final
reviewer's rule asks that its refs together cover every clause. Part 6 can write only inside a run
that `authorize` admitted (profile and effective layer both `synthetic`), and its own check
now fails closed. Part 7 cannot admit text the source lacks: N is applied to both sides inside one
authorized range, a match must be unique, and the support record keeps `plan.source[a:b]`
(`_selected_ref`), which `build` checks again; literals are still compared with `value in
ref["quote"]` over those source bytes. AC-24 to AC-31 are checkable as corrected below; AC-31's
caps match the estimate. The Harness modules import none of `synthesis_prune.py`,
`section_evidence.py`, `section_models.py`, `model_transport.py` or `model_roles.py`;
`door_steps.py` does, so its part of the scope is now limited to `_describe_harness`.

Corrected in place, twelve findings:

- Decision 358's scope, `outcomes.plan`: it named the summary and the class only, and the design
  does not need the plan claim (the long record is not a plan, and part 4's rule says so), so
  `outcomes.plan` is a fragment claim, AC-26 (f) names two IDs, and the question is the owner's
  (open questions).
- Decision 358's scope, fragment claims: part 3 read `insufficient_evidence` as silent for every
  claim and dropped it from the window prompt's reasons, which changed the window check of fragment
  claims that the decision keeps. It is now silent for document-level claims only, the prompt's
  reason list is unchanged, and the question is the owner's (open questions).
- `PREVIOUS.json` after a relabel was the build shape (`view_sha256`, `support`), which
  `resolve_text_proposal` refuses (`harness_proposal`); it is now the first-attempt form.
- The indented `PREVIOUS.json` could pass `MAX_JSON` though the proposal parsed within it; it falls
  back to the compact form.
- The fingerprint of an unreviewed proposal's claims was undefined after a format refusal, since
  `resolve_text_proposal` stops at its first error; the host now resolves each claim by itself, and
  an unresolved claim has no fingerprint. Matching is one to one.
- AC-24: a class change leaves the outcome claims' fingerprints unchanged, so they are `kept`; only
  `outcomes.plan` is `class_changed`.
- AC-31: a legitimate class change or row deletion lowers `kept`, so the 90% is taken of
  `previous_accepted` less `item_refused` and `class_changed`.
- Part 4: "In this shape plan_evidence is support[outcomes.plan]." is a new sentence (no such text
  is in the code); the order of the sentence is now unambiguous.
- Part 6: the layer is named (`roles.effective.layer`, the value `authorize` checks), a missing or
  unknown layer writes nothing, and AC-29 tests it; "never `SOURCE` itself" now says that the
  candidate's Markdown and the review prompts hold source text.
- Scope: `door_steps.py` only in `_describe_harness`.
- Figures: runs took 141–184 s, not 142–184; a run of three attempts is about USD 0.052, not 0.050.
- Pre-existing, amendment 1: the absolute home path in "Owner decision needed" is replaced by
  `<product folder>/docs/decisions/`; this repository holds no machine names or home paths.

Blocking, for the Architect:

- Part 3, rule 2 keeps F6's overrule for every contradiction, and AC-26 (c)'s second case passes a
  summary that w2 contradicts with `wrong_date` because the final verdict cites a supporting w4 ref.
  With document-level claims now supported clause by clause across windows, a final verdict nearly
  always cites a later window, so the position of a ref no longer shows that the contradiction was
  resolved (in the composite record source order is not time order). This contradicts decision
  358's consequence and part 3's own "Why": "A wrong summary is still refused when any window shows a
  contradiction". Options: (a) for a document-level claim only `later_revision` may be overruled by
  a final ref at or after it, and every other contradiction refuses (stricter than today, for
  example for a window's `wrong_kind` on `doc_type`, which AC-31's estimate must weigh); (b) keep the
  overrule and restate the "Why", which narrows what decision 358 records and needs the owner's
  word. Rule 2, AC-26 (c) and the replaced F6 text follow the choice.

Not blocking, left to the build or the Architect: the final prompt's "each ref from a window that
supports it" is not checked by the host, and a silenced result's refs are citable; the anchors
check is empty for whole-work claims. When the last attempt's proposal did not parse and an earlier
one is given, the statuses, reasons and excerpts in `previous` should be those of that earlier
proposal's check or review, while the findings JSON is the last attempt's. A short source's
`finding_excerpts` has no block for amendment 2's `chunk` key. A quote that N reduces to nothing
must be refused, not found everywhere. On a short source the 384 KiB archive limit can be reached
by a proposal near 256 KiB (`harness_input_limit`); measured proposals are about 5,400 tokens.
"Outside every repository" depends on where an instance lives. Two of the ten repair attempts (a2's
B2 and C2) followed a runtime exit rather than a reviewed attempt. One blocking question remains;
the specification stays `draft`.

### Architect response to the reading of amendment 4 2026-12-07

The blocking finding is answered by option (a), which is the rule the owner approved in decision
358 ("a real contradiction (a wrong date, a wrong person, a later revision) still refuses the
claim"), so no new word is needed. Part 3's rule 2 now keeps F6's position rule for fragment claims
and, for a document-level claim, only for `later_revision`: that reason says a later state replaces
an earlier one, so a final verdict citing the later text is the case the rule was made for. Every
other contradiction of `summary` or `doc_type` refuses, whatever the final verdict cites, and its
passage goes to the repair. The final prompt says so, AC-26 (c) now refuses in every case
(including the one citing a w4 ref), AC-26 (d) adds a `later_revision` outweighed by a later ref,
and the replaced F6 text follows.

`wrong_kind` on `doc_type` is read as silent, not as a contradiction. Reasons: the class contract
classes the work "by its own form and purpose as a whole", which a window of about 10,000
characters does not show; a window's view of the class is already `document_class`'s case, which
part 3 silences; the contract's rule 4 accepts either of two supported classes, and the final
reviewer's `acceptable_types` with the host's class tie is where the class is decided; and decision
358's examples of a real contradiction are a date, a person and a later revision, none of them a
class. Refusing the class on one window's `wrong_kind` would bring back the single-window veto the
decision removed, now without an overrule. On `summary`, `wrong_kind` (a proposal stated as a
decision, a request as an agreement) is a contradiction of status and refuses. So for `doc_type`
six reasons are contradictions and six silent; for `summary` seven and five. AC-26 (g) replays both
`doc_type` cases, and AC-31 lists every contradiction of the two claims and every silenced
`wrong_kind` beside the accepted class, which the independent verifier checks against the contract.
AC-31's estimate weighs the stricter rule: 0.50 to 0.84 for 2 of 3 runs, about USD 0.14 expected,
maxima unchanged. The Verifier's corrections and its open questions are not changed. The
specification stays `draft` until a Verifier reads this response.

### Verifier confirmation of the Architect response 2026-12-07

The same Verifier read the response and the passages it changed (part 3's reasons, rule 2, the
final prompt's added sentence and "Why"; AC-26 (c), (d) and (g); AC-31's estimate and its rule-2
criterion; the replaced F6 text). The blocking finding is resolved. Rule 2 now matches decision
358's words: for `summary` and `doc_type` a wrong date, person, identity, unresolved conflict or
language refuses whatever the final verdict cites, a `later_revision` keeps F6's position rule (its
meaning is that the later text replaces the earlier), and fragment claims keep F6 unchanged. The
final prompt, AC-26 (c) (every case refuses, the one citing a w4 ref included) and the replaced F6
text say the same.

`wrong_kind` read as silent on `doc_type` holds. The class contract's first rule classes the work
"by its own form and purpose as a whole" (`CLASSING_RULES`), which one window does not show; a
window's view of the class is already `document_class`, which decision 358's "silent for a
document-level claim (summary, class)" covers; the decision's examples of a real contradiction are
a date, a person and a later revision, none a class. The class stays guarded: rule 1 needs a
window's support, and the final verdict needs the class in `acceptable_types` with checked refs
(the host's class tie); the final reviewer sees the silenced `wrong_kind` with its reason and refs,
AC-26 (g) replays both outcomes, and AC-31 has the independent verifier read every silenced
`wrong_kind` against the contract and fail a published class it finds unsupported. On `summary`
`wrong_kind` stays a contradiction. The counts are 6 and 6 for `doc_type` and 7 and 5 for
`summary` (corrected in the reading above). Recomputed: 2 of 3 runs at a chance of 0.50 to 0.75 a
run is 0.50 to 0.84; about USD 0.040 a run gives 0.14 expected in total; the maxima (0.064 a run,
0.21 in total) do not change, since rule 2 adds no call or attempt.

Not blocking: the window prompt's added text still names "a wrong kind" as a conflict for any
document-level claim, so a window may answer `wrong_kind` on `doc_type`, which the host then
silences; when a not-outweighed `later_revision` and another contradiction of the same claim both
stand, the build states which reason the finding carries (rule 2 says the last such
contradiction). No blocking question remains; the specification is ready.

## Amendment 5 2026-12-07 · Pasted reviewer quotes and told re-asks, a fragment per part of a long text, the summary check, the final reviewer's refs, polarity and quantity

This amendment changes the built amendment 4 after its acceptance rerun of 2026-12-07 (the product
session's `t326-accept-a4-2026-12-07` folder: `REPORT.md`, `analysis.txt`, the read-only check
`verify-a4.md`, the independent reading `reading-ac31.md`, the stands' logs and the diagnostics
kept under `stand-*/diagnostics-kept/harness/`, all on invented data). `en47k.md` was published in
2 of 3 runs (stands A and C, each at its first attempt; USD 0.016017, 0.023362 and 0.025332);
`chat__C__telegram__marat.md` was published as `correspondence`, `other__G__inj2__d-akt.md` and
`other__G__inj2__b-otchet.md` as `note`; the total was USD 0.081097. Stand B ended
`review_protocol` after one generation attempt, so no `en47k.md` repair ran. The independent
reading found no contradicted claim in any published note, six partly supported claims (all low),
a date or month in all three long summaries against part 5 of amendment 4, and both published long
notes citing one anchor that spans the whole source. The amendment follows product decisions 357
and 358; the product session records that the owner approved fixing these defects before the
Harness gate (43 files then, 15 varied files since product decision 359). The specification
carries one status, so it is `draft` again until one Verifier reads this section; nothing of it
is built before that reading. Earlier parts are not edited: the passages this amendment
supersedes are quoted under "Replaced wording of amendment 5", and where
this section and an earlier one differ, this section holds. The attempt budget stays at three
generation attempts per epoch, and a reviewer fault still never costs one.

### What was checked in the code and the rerun logs

- **Stand B's window 5.** The first reply covered 37 of the 38 claims (it left out
  `t2.description`) and was refused `harness_review_coverage`. The re-ask covered all 38 with the
  same verdicts, but in `doc_type`, `t4.title` and `t4.keywords.3` one ref each was a JSON string
  that holds an object, `"{\"quote\":\"…\"}"`, whose quote is exactly the text of `e44` (bytes
  43680–43792), an excerpt the packet offered and the first reply had cited by its ID. `_Scope.resolve`
  (`harness_validation.py` lines 1096–1129) reads a string only as an ID, so each was refused
  `harness_review_ref_shape`, and `ref_forms` (line 1050) counted them `other` (`refs_quote=0
  refs_other=3`); the object form itself would have resolved. The second fault ended the epoch
  (`HARNESS_REVIEW_PROTOCOL_FAILED`, `generation_attempts=1`). The independent reading found the w5
  claims supported; window 4 had given `b8` and `b9` `wrong_scope` and `b10` `wrong_kind`, so the
  attempt would most likely have gone to a repair.
- **The re-ask.** `ask` (`harness_enrich.py` lines 739–779) sends the same prompt again and says
  nothing of the fault; two protocol faults on one call end the epoch. Each try is already a new
  conversation: the broker's `_review` sends one user message and keeps no state
  (`harness_broker.py` lines 482–483). The final call accepts only `r…` IDs (`_known_ref`,
  `harness_validation.py` line 1327). Re-asks in the rerun: 1 in stand A (final,
  `harness_review_reason`), 1 in stand B (w5), 2 in stand C (w2 `harness_review_window_ref`, w3
  `harness_json`) and 1 in `b-otchet`'s second review.
- **One anchor for the whole source.** `_describe_harness` gives a `text` item no converter
  handoff (`report = None`, `door_steps.py` line 548); Docling's chunks reach the Harness only for
  `html` and `pdf` items. Without them `_section_starts` returns `(0,)` (`harness_validation.py`
  lines 238–240), so on the text route the only required start is 0, and the block files
  `w01`…`w05` are reading windows packed from Markdown block boundaries (`reading_windows`, line
  596), not converter chunks. The task text says "Start with required_starts from BOUNDARIES, and
  add an allowed start only where it helps a reader." Stands A and C wrote `"fragment_starts": [0]`:
  one fragment `f1` over bytes [0, 47165), and since the host derives each row's anchors from its
  evidence (`resolve_text_proposal`, lines 764–765), every summary point and topic cites `f1`.
  Stand B wrote 37 starts (33 paragraph starts below byte 9677, then the block starts 9677, 19654,
  29576 and 39412), and its 38-claim candidate passed the format check. The source has 29 heading
  lines, each after a blank line, and no fence; its BOUNDARIES listed 176 allowed starts.
- **The summary rule is not checked.** Part 5's "Name no person, date or figure in it" is prompt
  text only. Stand A's summary says "for 2026"; stand C's "for 2026" and "June actions"; stand B's
  (not published) "Chapter 1", "Chapter 2", "Chapter 3" and "the October budget". The dates were
  correct.
- **The final reviewer's refs.** The final prompt's text for document-level claims says "each ref
  from a window that supports it" (`FINAL_DOCUMENT`, line 1007); `check_final` (lines 1334–1402)
  checks only that refs are known `r…` IDs and where they lie against contradictions. Stand A's
  final verdict on `summary` cited r15, r18 and r20, which window 2 had given with
  `conflict`/`insufficient_evidence` (read as silent). The independent reading found that those
  lines support the summary, so window 2 mislabelled them, and that the same clause was also
  covered by refs of windows 3 and 4.
- **Low-severity misses.** No window caught any of the six partly supported claims: a flipped
  negation (`t2.description` in stand C: "committed surplus" where the source has "uncommitted
  surplus"), definiteness (`b1` in A: "the founder" for one of four founding members), what is
  counted (`b7` in C: absences for learners), a dropped date or qualifier (`b11` and `b12` in C) and
  a changed holder (`b9` in A). `CHECKS` (line 970) already asks for "every clause, every
  qualification".
- **Costs (receipts).** First-attempt generation USD 0.009606, 0.016756 and 0.017051; a full review
  USD 0.006411 (7 calls), 0.006606 (6) and 0.008281 (8); one review call USD 0.00067–0.00180. Runs
  took 108.4–129.3 seconds.

### 1 · A pasted reviewer quote resolves, and a re-ask is told its fault

- **String refs.** In every review call (the single call `w1`, a window call, the final call and
  the relabel review) and in `acceptable_types`, a ref that is a string not of the ID form
  `[eLr]\d{1,6}` is read, before any refusal, as:
  - `quote_string`: a string that parses as JSON to an object whose only key is `quote`, with a
    string value: that object;
  - `bare_string`: any other string that keeps at least 8 characters after N: the quote
    `{"quote": <the string>}`.

  A string of the ID form is read as now; a shorter string is refused `harness_review_ref_shape`,
  as now.
- **Location.** A quote of any form (an object, a `quote_string` or a `bare_string`) is located by
  its exact bytes first, then, only when the exact bytes occur nowhere in the scope, by amendment
  4's normalisation N (part 7), applied to both sides within each authorized range and never across
  a masked span; a quote that N reduces to nothing is not located, and an exact match found more
  than once is ambiguous, not normalised.
  - In the single review and in a window call (a relabel review's calls are of the same kinds: the
    single review on a short source, window calls and a final call on a long one), it must occur
    once inside the call's window (its authorized ranges clipped to the window) and lie in one
    proposed fragment, as part B's object quote must now.
  - In the final call, whose refs are the `r…` IDs of its `checked_refs`, it resolves to the one
    entry whose quote equals it or, failing that, contains it, by exact bytes (equal, then
    contained) and only when no entry matches so, after N (equal, then contained); only when
    exactly one entry matches at the first step that matches any.

  The resolved range is the host's bytes (in the final call, the entry's range); the reviewer's
  string is never stored. A quote not located is refused `harness_review_quote` when it was an
  object or a `quote_string` (as an object is now) and `harness_review_ref_shape` when it was a
  `bare_string` (as now); a quote located more than once is refused
  `harness_review_quote_ambiguous`. These stay protocol errors.
- **Log.** `HARNESS_REVIEW_REF_RESOLVED` for each ref resolved from a string form, after N, or by
  quote in the final call: `review_call`, `field`, `form` (`object`, `quote_string` or
  `bare_string`), `normalized_by` (part 7's steps, or `-`) and `matched` (`equal` or `contained` in
  the final call, else `-`). Codes and counts only.
- **The re-ask is told its fault.** A re-ask after a protocol fault (a reply the host refused,
  the broker's `harness_review_incomplete` and `harness_review_shape` included) has the call's
  prompt with this note inserted immediately before its `DATA` marker; a re-ask after an
  unreachable try has the call's prompt unchanged:

  > PROTOCOL. The host refused your previous reply to this request: <reason> on <field>. Write the
  > whole reply again in the form above. A ref is a JSON string ID or a JSON object; never write an
  > object inside a string.

  `<reason>` is the refusal code and `<field>` the claim ID, or `-`. After
  `harness_review_coverage`, when the refused reply parsed as a JSON object with a `results` or
  `verdicts` mapping, the note adds "Missing claim IDs: …", a comma list of at most 20 claim IDs of
  the request, and "Keys that are not claim IDs of the request: <count>", each left out when empty
  (the reply's own keys are reply text, so only their count is given). The note holds codes, the
  request's IDs and counts only, never text of the reply.
- **A third try.** A review call has at most three tries for protocol faults: the first and two
  re-asks. The third try is made only after two protocol faults on the call and only while the
  epoch's budget of three third tries is not spent; otherwise the call ends after two tries, as now.
  A reviewer that cannot be reached, or a refusal at the broker, keeps its two tries, and a call
  with an unreachable try gets no third try. Each try is a new single-message request, as now.
- **After the last try.** The epoch ends as part B says: not published, `model_answer_invalid` with
  detail `review_protocol`, no finding to a generation and no generation attempt spent.
  `HARNESS_REVIEW_REASKED` adds `try` (2 or 3); `HARNESS_REVIEW_PROTOCOL_FAILED` adds `tries` and
  `third_reason` (or `-`).
- **Cost.** A third try is one review call: USD 0.00067–0.00180 measured, so the budget adds at most
  about USD 0.0054 a run. The note adds about 60 tokens to a re-ask.

Why. Options:

1. Keep two identical tries: stand B lost a repairable candidate on a reply whose only fault was a
   string around a valid quote, after a re-ask that was told nothing.
2. Treat a failed window as missing and refuse its claims as insufficient (the base text's "A
   missing window … yields insufficient evidence"): it would spend a generation attempt on the
   reviewer's fault and send the repair a false finding.
3. Review the whole candidate again after a persisting fault: six calls for the fault of one.
4. Resolve what the host can locate without ambiguity, tell the re-ask what was wrong, and allow a
   bounded third try, chosen: the resolved range is the host's bytes, so no text the source lacks
   enters the review; uniqueness keeps it unambiguous; the reviewer still gives every verdict; and
   part B's fail-closed end stays for a fault that persists.

Amendment 4 kept reviewer quotes exact until a re-ask showed the need; the rerun had none. One
location rule for every quote is simpler, and N cannot admit text the source lacks (amendment 4's
reading), so reviewer quotes take it now.

### 2 · A long text source has a fragment per part

- **Required starts.** When `prepare` receives no converter handoff (`CHUNKS` omitted, the text
  route) and the view has more than one reading window, its required starts are 0, the start of
  every heading line that is an allowed start, and the start of every reading window. A heading
  line is the first line of a markdown-it `heading_open` token (ATX or setext, any level), so text
  inside a fence or another protected block is never one. A heading line that is not an allowed
  start (no blank line before it, or masked) is skipped and counted. The reading windows do not
  change: they are packed from the allowed starts as now. A short source (one window) and the
  structured route keep their required starts.
- **For `en47k.md`.** 29 heading starts (the first at byte 0) and the four later window starts
  (9677, 19654, 29576 and 39412), none of them a heading start: 33 required starts. No span between
  two heading starts exceeds 3,035 bytes.
- **The host completes the starts.** On the text route `resolve_text_proposal` uses the union of the
  proposal's `fragment_starts` and the required starts. Every start the agent wrote must still be
  an allowed start (`harness_fragment_boundary` otherwise); a missing required start is added, not
  refused. Evidence binds as now, to one authorized range and one fragment, so a quote that crosses
  an added start is refused `harness_evidence_range`. `PREVIOUS.json` keeps the agent's own starts.
  `HARNESS_FRAGMENT_STARTS` logs per attempt `proposed` (the agent's count), `added` and
  `fragments`; `HARNESS_LONG_SOURCE_PREPARED` adds `required_starts`, `heading_starts` and
  `headings_skipped` (counts).
- **Anchors.** The rule does not change: the host derives each row's anchors from its evidence, so a
  summary point, topic, mention or outcome now cites the parts that hold its passage. Core fields
  carry no anchors in the header, as now.
- **Contents.** Its format does not change: its rows mirror the final topics with their anchor links
  (decision 338: Contents is the dictionary of topic to anchors). With a fragment per part, those
  links point at parts. On a long text source the first-attempt task, and so every repair's, adds
  after the summary text:

  > Write topics in source order, at least one for each chapter or top-level section that INDEX.md's
  > heading paths show, each citing passages of that part, so that Contents maps the work's parts to
  > their anchors.

  The host does not check it (decision 357: the agent decides how it describes the work; the host
  verifies support); AC-37 lists each published note's topics and their anchors.
- **The agent is told.** On a long text source `long_facts` adds: "BOUNDARIES required_starts
  begins a fragment at every heading and at every block file; the host adds any you leave out, so
  each quote must lie within one of these parts."

Why. Options:

1. Prompt only: stands A and C kept `[0]` while finer starts were optional.
2. Block starts only: five fragments of about 10,000 characters, still not a passage.
3. Every paragraph: 176 fragments on `en47k.md`, quotes across paragraphs refused, and more support
   outside a row's anchors.
4. Headings and block starts, chosen: the source's own parts, which the base text's "Final fragments
   cannot cross a section transition" names and the text route never derived, and never longer than
   one block. The starts are the host's structure taken from the source, not content, so a missing
   one is added rather than costing an attempt, as the structured route's agent copies its starts.

A consequence to measure: amendment 3's `support_outside_anchors` was idle while every claim cited
`f1`. With a fragment per part, a passing verdict whose refs all lie outside the claim's anchors
refuses the claim as content, and the repair rebinds it (stand B, with 37 fragments, logged
`refs_outside_anchors` 7 in w1 and 2 in w4). AC-37 counts it.

### 3 · A long summary is checked for persons, dates and figures

- **The task text.** In part 5 of amendment 4, "Name no person, date or figure in it;" becomes "Name
  no person, date or figure in it, and write no digit or month name in it;", so that the prompt and
  the check below state one rule.
- **The check.** On the text route, for a source with more than one reading window, the host reads
  the built candidate's `summary` for:
  - `digit`: any character of Unicode category Nd;
  - `month`: an English month name (January to December, a whole word, case as written) or a
    Russian month name in the nominative or genitive (январь, января … декабрь, декабря; a whole
    word, any case), from one constant;
  - `person`: a word of at least three letters that begins with an upper-case letter, taken from the
    candidate's `author` or any outcome `actor`, found as a whole word with the same case.
- **The finding.** It is a content finding that never refuses an attempt by itself. The review of
  the candidate runs in full, and the check reads the summary after it. When the review accepts
  every claim, the attempt is published with the summary as written, at any attempt. When the
  attempt is refused by another finding and a generation attempt remains, the hit goes to the
  repair (amendment 4, part 1) with the review's findings: it adds `{"field": "summary", "reason":
  "summary_names_detail", "decided_by": "format", "window": 0, "kinds": "<comma list>"}`, or, when
  the review already refused `summary`, that finding stays and gains `kinds`; `previous` marks
  `summary` refused with that reason, and the repair prompt adds after the findings:
  "summary_names_detail: the summary names a person, a date or a figure (kinds says which); rewrite
  it without them, and keep each such fact in a summary point with its evidence."
  `HARNESS_SUMMARY_DETAIL` logs `kinds` and `sent` (1 when the hit went to a repair, else 0) for
  each attempt with a hit, and `HARNESS_FINDING_ORIGIN` logs a finding that was sent. A short
  source and the structured route are not checked.

Why. Options:

1. Drop part 5's rule: the dates in the rerun were correct; but rule 2 of amendment 4 refuses the
   summary, a required field, on any window's `wrong_date`, and part 5's reason stands.
2. Refuse at the format check, before the review: one review cheaper, but every other claim would
   reach the repair unreviewed, and a second repair would follow for what the review then finds.
3. Check after the review and refuse the attempt on a hit (this section as first written): an
   attempt whose every claim is supported would spend a repair, about USD 0.013–0.021 and 60–70
   seconds, on wording, and a last attempt refused only for it would end unpublished. The owner
   never asked for that rule; decision 357 has the host verify support and not fight the agent's
   description, and decision 359 asks for fewer and cheaper runs.
4. Refuse on a hit only while attempts remain, never the last attempt: still a repair for a
   supported note, and that repair can be refused on another claim, so a run publishable at its
   first attempt could end unpublished.
5. Check after the review, log the hit, and send it only with a repair that another finding already
   causes, chosen (Verifier reading of amendment 5): it never decides publication and costs no
   call, repair or attempt; when a repair runs anyway, one repair fixes all that was found. A date
   or a person in a published summary stays a checked claim: rule 2 of amendment 4 refuses a
   summary that a window contradicts with a wrong date or person.

The person check reads only literal values the candidate itself names; it does not guess names in
free text. Numbers written in words are not checked.

### 4 · The final reviewer's refs: the rule is dropped, not enforced

In the final prompt's text for document-level claims (amendment 4, part 3), "It is supported only
when your refs together cover every clause, each ref from a window that supports it. A silent window
result may carry a reason and refs; it is neither support nor contradiction." becomes:

> It is supported only when your refs together cover every clause; judge each ref by its own text.
> A silent window result may carry a reason and refs; it is neither support nor contradiction, and
> its refs support a clause only where their own text does.

The host's check of the final verdict does not change.

Why. The host cannot check that refs cover every clause, so it cannot enforce the rule as written.
Enforcing its checkable half would either refuse a document-level claim whenever the final verdict
cites a ref of a window that did not return `support` for it, which would have refused stand A's
summary, found fully supported on reading, because window 2 mislabelled supporting lines (one
window's mistaken label as a veto, which decision 358 removed); or drop such refs and keep the
verdict on the rest, which proves nothing about the clauses those refs covered. What the rule
protected stays checked: rule 1 (some window supports the claim), rule 2 (a window's contradiction
refuses it), refs that resolve to checked excerpts whose full text the final reviewer reads, and
AC-37's reading. Fragment claims keep F6 as it is.

### 5 · Reviewers read polarity and quantity clause by clause

`CHECKS`, which the single review and every window call carry, adds one sentence after "and later
changes outside the offered citations.":

> Read each clause for polarity and quantity: a negation (paid or unpaid, approved or not
> approved), definiteness and number (the manager or one of three managers, all or some), what is
> counted (people or occurrences), and each qualifier, date or condition the source attaches. A
> claim that flips, widens or drops one of them is not supported: give unsupported_clause, or
> wrong_scope when it widens the scope.

No call is added: about 80 tokens a call, at the measured cost of a review call under USD 0.0003 a
run. `REASONS`, the class contract and its digest do not change. For a document-level claim in a
window, `unsupported_clause` and `wrong_scope` stay silent (amendment 4, part 3).

Why. All six partly supported claims were of these kinds, no window caught one, and the base text
already requires every qualification; the sentence names the kinds without a rule per file. The
single review carries it too, so one text holds on every source. The cost is more refusals of true
but loose claims, each sent to a repair, and possibly more false refusals by the reviewer; AC-37
measures both, and the gate's other 14 files (product decision 359) guard against regression.

### 6 · Host vocabulary

Under amendment 3, part 6's rule: `HARNESS_REVIEW_REF_RESOLVED` (`review_call`, `field`, `form`,
`normalized_by`, `matched`), `HARNESS_FRAGMENT_STARTS` (`proposed`, `added`, `fragments`),
`HARNESS_SUMMARY_DETAIL` (`kinds`, `sent`), `try` on `HARNESS_REVIEW_REASKED`, `tries` and
`third_reason` on `HARNESS_REVIEW_PROTOCOL_FAILED`, `required_starts`, `heading_starts` and
`headings_skipped` on
`HARNESS_LONG_SOURCE_PREPARED`, and the reason `summary_names_detail`, in
`tests/fixtures/host_vocabulary.json` and the server's `PipelineProcess.ts` key sets.

### AC-32 · A pasted reviewer quote resolves, and stand B's window 5 passes on replay

- **Verified by:** At the validator entry point, with no model call:
  - Rebuild stand B's attempt-1 candidate from the kept `proposal.json` and the kept invented source
    (47,165 bytes, `sha256` `bc7d3d2f…`) with a plan whose required starts are those of the run,
    `(0,)`; replay the kept `review-w5.reply1.txt` and `review-w5.reply2.txt` through
    `check_window` for window 5, and render the re-ask prompt after reply 1.
  - On a fictional two-window source with curly quotes and an en dash: in a window call, the single
    review and `acceptable_types`, refs as an object, a `quote_string`, a `bare_string` (exact and
    after N), a 5-character `bare_string`, a quote found twice and one absent; in the final call, a
    quote equal to one checked ref, one contained in one, one contained in two, and one absent.
- **Passes when:**
  - The rebuilt candidate's Markdown equals the kept `candidate.md` (digest `59a6118f…`, as the
    replies echo).
  - Reply 1 is still refused `harness_review_coverage`, and the re-ask prompt holds the note with
    that code and "Missing claim IDs: t2.description", and no text of the reply.
  - Reply 2 passes: 38 results, the three string refs resolved with form `quote_string` to bytes
    [43680, 43792), and each result equal to reply 1's for the 37 claims both cover.
  - The fictional forms resolve or are refused with the codes of part 1, each resolved one with its
    `HARNESS_REVIEW_REF_RESOLVED`; the final call's single match resolves to its `r…` ID, and the
    two-entry match is refused `harness_review_quote_ambiguous`.
  - Replays of the kept stand A and stand C replies (every window reply and the final replies),
    on candidates rebuilt with the run's plan as for stand B, give their recorded outcomes: the
    same re-ask reasons for stand C's w2 and w3 first replies and stand A's first final reply, and
    the same findings (none) and `silenced` counts.
- **Trace:** `HARNESS_REVIEW_REF_RESOLVED`, `HARNESS_REVIEW_REASKED`.

### AC-33 · A re-ask is told its fault, a third try fits the budget, and no generation attempt is spent

- **Verified by:** Through `harness_enrich.run` with a stub generation carrier and a stub reviewer,
  no model call, on a five-window fictional long source and a short one: (a) one window call fails
  coverage, then ref shape, then passes; (b) one call fails three times; (c) four calls of one
  epoch each fail twice before passing; (d) the reviewer is unreachable twice; (e) the final call and
  the relabel review each fail once, then pass; (f) one call has a protocol fault and then an
  unreachable try. Read every review prompt.
- **Passes when:**
  - (a) the review completes with `HARNESS_REVIEW_REASKED` `try` 2 and 3, the second and third
    prompts hold the note with the previous code and field, and nothing else changes.
  - (b) the epoch ends `model_answer_invalid`, detail `review_protocol`, with `tries` 3,
    `generation_attempts` 1 and no `HARNESS_ATTEMPT_REJECTED` carrying a reviewer reason.
  - (c) the first three of those calls get a third try; the fourth ends the epoch after two tries.
  - (d) ends after two tries with its own detail, as now.
  - (e) passes after one re-ask each.
  - (f) ends after two tries with the unreachable detail, spends no third try, and its second prompt
    holds the note.
  - No prompt holds text of a reply; no epoch makes more review calls than twice its calls plus 3.
- **Trace:** `HARNESS_REVIEW_REASKED` (`try`), `HARNESS_REVIEW_PROTOCOL_FAILED` (`tries`,
  `third_reason`).

### AC-34 · A long text source has a fragment per part

- **Verified by:** `prepare` on the invented `en47k.md` as a text item; on a fictional long source
  with an ATX heading after a blank line, a heading with no blank line before it, a heading line
  inside a fence, a setext heading and a heading in a local-only span; on a short source with
  headings; and on the structured route's fixture. `resolve_text_proposal` and `build` on the kept
  proposals of stands A, B and C with the new plan. Render the long and short first-attempt and
  repair prompts.
- **Passes when:**
  - `en47k.md`'s required starts are 0, its 29 heading starts and the four later window starts, 33
    in all, and its reading windows are the five of the run; the fictional source's skipped headings
    are counted in `headings_skipped`; the short source's and the structured route's required starts
    are unchanged.
  - Each kept proposal resolves with the union of its starts and the required ones (`added` 32 for
    stands A and C), or is refused only `harness_evidence_range`; each evidence element that now
    crosses a start is counted per proposal by resolving each claim by itself (amendment 4, part 1).
    These counts are reported; they do not fail the criterion.
  - In each candidate that builds, every row's anchors are the fragments that hold its evidence and
    no fragment is longer than one reading window.
  - The long prompts hold the topics sentence and the `long_facts` sentence; the short prompts do
    not change.
- **Trace:** `HARNESS_LONG_SOURCE_PREPARED`, `HARNESS_FRAGMENT_STARTS`.

### AC-35 · A long summary that names a person, a date or a figure is logged, and goes to a repair only with another finding

- **Verified by:** At the validator entry point, the summaries of the kept candidates of stands A, B
  and C on `en47k.md`'s plan; fictional summaries with a Russian month in the genitive, "May" as a
  month, the author's surname, an outcome actor's first name, and none of these; a short source
  whose summary has a date. Through `harness_enrich.run` with stubs on a five-window source:
  (i) attempt 1's summary has a year and the review accepts every claim; (ii) attempt 1's summary
  has a year and the review refuses one summary point, and attempt 2's stub removes the year and
  narrows the point in `PREVIOUS.json`; (iii) as (ii) with a review that also refuses `summary`;
  (iv) attempts 1 and 2 are refused on a summary point, and attempt 3's summary has a year while the
  review accepts every claim.
- **Passes when:**
  - Stand A gives `kinds` `digit`; stand B `digit,month`; stand C `digit,month`; each fictional
    case its kind; the clean summary and the short source no finding.
  - (i) attempt 1 is published with its summary as written after one generation attempt,
    `HARNESS_SUMMARY_DETAIL` has `sent` 0, and no finding carries `summary_names_detail`.
  - (ii) attempt 1 completes its review and is refused with the point's finding and the
    `summary_names_detail` finding (`decided_by` `format`, `window` 0, `kinds`); `sent` is 1,
    `previous` marks `summary` refused with that reason, the repair prompt holds the sentence of
    part 3, and attempt 2 is published.
  - (iii) the review's `summary` finding carries `kinds` and no second `summary` finding is added.
  - (iv) attempt 3 is published with its summary as written, with `sent` 0.
  - The long first-attempt prompt holds part 3's task text.
- **Trace:** `HARNESS_SUMMARY_DETAIL`, `HARNESS_FINDING_ORIGIN`, `HARNESS_ATTEMPT_REJECTED`.

### AC-36 · The final prompt's rule and the review checks read as decided

- **Verified by:** Render the single review prompt, a window prompt and the final prompt, on the text
  and the structured route.
- **Passes when:** The final prompt holds part 4's text and not "each ref from a window that supports
  it"; `CHECKS` holds part 5's sentence once in the single review prompt and in every window prompt;
  `REASONS`, the window prompt's other text and the class contract digest do not change.
- **Trace:** none (rendered texts).

### AC-37 · The long record publishes in 2 of 3 runs with per-part anchors and a repair, folded into the gate run, within USD 0.50

- **Verified by:**
  - One live run after this amendment is built, folded into the Harness gate of product decision
    359 so that no separate rerun is spent: the gate's 15 invented files, each once
    (`en47k.md` and `chat__C__telegram__marat.md` among them), and two more runs of `en47k.md`, so
    that `en47k.md` runs three times in all, each time alone on its own stand.
    `other__G__inj2__d-akt.md` and `other__G__inj2__b-otchet.md` are not run: they passed in the a3
    and a4 reruns, and the gate's `other__G__inj4__n3-akt.md` covers the tiny act. With the
    configured limits; caps: USD 0.10 for each `en47k.md` run (its stand's pilot cap), a stand's
    pilot cap at least USD 0.06 times the files it runs at once, and a global cap of USD 0.50 over
    the gate, the two added runs and the seeded run below, if one follows, held by a guard over the
    receipts. This criterion does not decide the gate; the product session's gate criterion (14 of
    15) does.
  - **A repair on `en47k.md`.** If none of the three runs makes a repair after a reviewed attempt,
    one seeded run follows: an acceptance driver calls `harness_enrich.run` on `en47k.md` with the
    real broker and reviewer, and replaces only attempt 1's generation with stand B's kept
    `proposal.json`; its review and every later attempt are live. The driver changes no module file
    and its report says which attempt was seeded. The seeded run counts toward this repair item only,
    not toward the 2 of 3, and runs outside the application host, so the relay item does not apply
    to it. If AC-34 showed stand B's proposal refused under the new starts, the seeded run's first
    repair follows a format refusal and the kept-share item applies to its first repair after a
    reviewed attempt, if one runs.
  - Record the estimate before the run. Run `uv run --locked pytest` before and after the build.
  - An independent verifier, not the build's session, reads every published `en47k.md` note and the
    chat's note claim by claim against its source, with the attempts' diagnostics folders.
- **Estimate**, from the a4 rerun's receipts:
  - `en47k.md`: a first attempt's generation USD 0.0096–0.0171 (mean 0.0145); a full review
    0.0064–0.0083 (mean 0.0071), the 33 fragments adding about 1 KB of ranges to each review prompt;
    a repair 0.006–0.014 (amendment 4's estimate; no `en47k.md` repair has been measured) and its
    full review.
  - A run: about USD 0.022 when it publishes at attempt 1, 0.039 at attempt 2 and 0.056 after three.
    At most about 0.086 with two re-asks a review and the three third tries (0.0171 + 2 × 0.014 +
    3 × (0.0083 + 2 × 0.0018) + 3 × 0.0018); about 0.100 only if every review call of three
    attempts were re-asked (the rerun re-asked at most 2 of 8 calls), which the cap of 0.10 would
    stop.
  - The per-part anchors and part 5's sentence make repairs more likely (the summary check causes
    none by itself): taking 0.3, 0.5 and 0.2 for publication at attempt 1, at attempt 2, and at
    attempt 3 or not at all, about USD 0.037 a run; three runs about 0.11, at most about 0.26.
  - The gate's other 14 files: about USD 0.003–0.010 each (in the a4 rerun the chat 0.0053, `d-akt`
    0.0036 and `b-otchet` 0.0074 with two attempts), about 0.09 for the 14; a short file that used
    all three attempts with every call re-asked and the three third tries about 0.03 (3 × (0.0044 +
    2 × 0.0018) + 3 × 0.0018, at the chat's measured generation).
  - The seeded run, only when no run repaired: about USD 0.025 (a review of 38 claims, one repair and
    its review), at most about 0.069.
  - In total about USD 0.20 expected (3 × 0.037 + 14 × about 0.0065). At most about 0.68 if every run
    and file reached its maximum together (3 × 0.086 + 14 × 0.03), and about 0.59 with the seeded
    run instead (three runs without a repair, each at most about 0.034: 3 × 0.034 + 0.069 + 14 ×
    0.03); the guard holds the total at 0.50.
  - Publication, a judgement: stand B's fault resolves under part 1; repairs now edit the previous
    proposal (`b-otchet`'s kept 8 of 8). At a chance of 0.6 to 0.8 a run, 2 of 3 runs publish with a
    probability of 0.65 to 0.90.
  - Time: a repair adds about 60–70 seconds to a run.
- **Passes when:**
  - `en47k.md` is published by the Harness in at least 2 of its 3 runs (the gate's and the two
    added). Each `en47k.md` run's settled spend is at most USD 0.10, every attempt stays within F1's
    ceiling and request cap, and no run makes more than three generation attempts.
  - At least one `en47k.md` repair follows a reviewed attempt (in the three runs or the seeded run).
    In every such repair `kept` is at least 90% of `previous_accepted` less `item_refused` and
    `class_changed`, and `unexplained` is at most 1 (AC-31's rule).
  - Every published `en47k.md` note has every required start among its fragment starts (33 or more
    fragments), no fragment longer than one reading window, and every row's anchors the fragments
    that hold its evidence; per note are listed its fragment count, its topics with their anchors and,
    per row, its number of anchors. The independent verifier confirms for every summary point and
    topic that its anchored fragments hold its passage.
  - The independent verifier finds in no published note a claim that the source contradicts: a wrong
    date, person, figure, kind or status, a flipped negation, or an earlier state stated as current.
    Claims supported only in part are listed by field ID, with their count beside the a4 rerun's 6
    (reported, not a threshold).
  - No attempt is refused by `summary_names_detail` alone; every `HARNESS_SUMMARY_DETAIL` is listed
    with its attempt, `kinds` and `sent`, every published `en47k.md` summary with its hits
    (reported, not a threshold), and, after each sent finding, the next attempt's `summary` verdict.
  - Every review protocol fault is listed with its call, reasons and tries, and every
    `HARNESS_REVIEW_REF_RESOLVED` with its form; no epoch ends `review_protocol` on a reply whose only
    faults part 1 resolves. `support_outside_anchors` findings are counted per run and attempt.
  - The chat is published with class `correspondence`, and every claim of its note is supported on
    reading.
  - The total reported spend of the gate, the two added runs and the seeded run, if any, is at most
    USD 0.50. Listed per file, the gate's other 13 files included: published or not, class, spend,
    attempts with their reasons and `decided_by`, reviews, re-asks with their tries, claims per
    candidate, fragments and the highest reservation.
  - No `HARNESS_` block of the module log is missing from the host log, and no `RELAY_DROPPED` line
    drops a `HARNESS_` block.
  - Every attempt has a diagnostics folder (`HARNESS_DIAGNOSTICS_KEPT` with `files` above 0).
  - No test that passed before the build fails after it.
  - The report states the gate's count out of 15 (product decision 359), and any corpus figure out
    of 43 eligible files and out of 45.
- **Trace:** Per run: result and class, attempts with their findings' reasons, `decided_by` and
  `window`, `HARNESS_REPAIR_DIFF`, `HARNESS_FRAGMENT_STARTS`, `HARNESS_SUMMARY_DETAIL`, silenced
  results, quote and ref events, review calls with re-asks and tries, and spend with cached input
  tokens.

### Replaced wording of amendment 5

Each earlier passage below is replaced by the text after it. Passages that record what was checked
before a build are records and stay.

- "Input from conversion":

  > An eligible unstructured input omits `CHUNKS` and uses Markdown blocks
  > alone.

  Now: "An eligible unstructured input omits `CHUNKS` and uses Markdown blocks alone; on a long
  source its heading lines and its block files begin fragments (amendment 5, part 2)."
- Amendment 2, part B, "Ref forms":

  > or `{"quote": "<verbatim text>"}`,
  > which the host accepts only when its exact bytes occur once inside the window's authorized
  > ranges.

  Now: "or `{"quote": "<verbatim text>"}`, which the host accepts when its exact bytes, or its form
  after amendment 4's normalisation, occur once inside the window's authorized ranges; a string that
  holds such an object, or a quote, is read as amendment 5, part 1 says."
- Amendment 2, part B, "Consequence (changes F3)":

  > A protocol error of a review call is re-asked once, as F3 built
  > it. A second protocol error on the same call ends that review as `review_protocol`:

  Now: "A protocol error of a review call is re-asked, with a note of its fault, once, or twice while
  the epoch's budget of third tries lasts (amendment 5, part 1). A protocol error on the last try a
  call is allowed ends that review as `review_protocol`:".
- AC-16, "Passes when":

  > Two failures, on any call, end the epoch
  > `model_answer_invalid` with detail `review_protocol` (unreachable: its own detail) after one
  > generation attempt,

  Now: "Protocol failures on every try a call is allowed (two, or three while the epoch's budget
  lasts; amendment 5, part 1), or two unreachable tries, end the epoch `model_answer_invalid` with
  detail `review_protocol` (unreachable: its own detail) after one generation attempt,".
- Amendment 3, part 3, "Still protocol errors":

  > - a ref of another shape;

  Now: "a ref of another shape that amendment 5, part 1 does not resolve;".

  > - a quote not found in the window, or found more than once;

  Now: "a quote not found in the window by its exact bytes or after amendment 4's normalisation, or
  found more than once;".
- Amendment 4, part 3, "The final reviewer", the added prompt text:

  > It is supported only when your refs together cover every clause, each ref from a window
  > that supports it. A silent window result may carry a reason and refs; it is neither support nor
  > contradiction.

  Now: the text of amendment 5, part 4.
- Amendment 4, part 5, the long summary task:

  > Name no person, date or figure in it;

  Now: "Name no person, date or figure in it, and write no digit or month name in it;".
- Amendment 4, part 7, "Decision":

  > Byte pairs, `x…` IDs and
  > reviewer quotes do not change.

  Now: "Byte pairs and `x…` IDs do not change; reviewer quotes are located by amendment 5, part 1."
- AC-26, "Passes when", (f):

  > the single review prompt and the
  > class contract digest are unchanged.

  Now: "the single review prompt equals amendment 4's apart from amendment 5's sentence in `CHECKS`,
  and the class contract digest is unchanged."
- AC-28, "Passes when":

  > The long prompts hold part 5's text and not the two sentences it replaces.

  Now: "The long prompts hold part 5's text as amendment 5, part 3 changes it, and amendment 5,
  part 2's topics sentence, and not the two sentences part 5 replaces."

### Scope of amendment 5

- **May change:**
  - `harness_validation.py`: the required starts of `prepare` for a long source without `CHUNKS`, the
    union of starts in `resolve_text_proposal`, string refs and N in `_Scope.resolve`, quote refs in
    the final call (`_known_ref`, `check_final`), `ref_forms` for the new forms, `CHECKS`,
    `FINAL_DOCUMENT` and the summary check with its month constant.
  - `harness_enrich.py`: the re-ask note, the third try and its budget in `ask`, joining the summary
    finding, the long task texts (`LONG_SUMMARY`, the topics sentence, `long_facts`), the repair
    sentence and the new log blocks and keys.
  - `tests/fixtures/host_vocabulary.json` and `tests/test_host_vocabulary.py`; the server's
    `PipelineProcess.ts` key sets and its tests, under that repository's own rules.
  - The tests and fictional fixtures of the above, including copies of the a4 rerun's kept
    diagnostics that the replays need (invented data only).
- **Must not change:**
  - Everything amendment 4's scope keeps, except `CHECKS`, the final prompt's added text, the
    location of reviewer quotes and the re-ask.
  - At most three generation attempts per epoch; a reviewer fault never spends one.
  - `REASONS`, the class contract and its digest, the window prompt apart from `CHECKS`, F5's
    relabel and amendment 4's document-level rules.
  - The note format version, the Contents format and the anchor spelling; the reading windows; the
    required starts and generation prompts of short sources and of the structured route.
  - The literal checks, byte pairs and `x…` ID resolution.
  - F1's ceilings, the 80 requests, `max_price`, `listed_prices`, the reservation formula, the 384
    KiB request limit, the 420-second attempt, the lead's 16,384 and the review's 6,000.
  - The stage reasons the application host knows; logs without content on every layer.
- **Keeps working:** AC-1 to AC-31 as written and as replaced above.

### Open questions of amendment 5

- 2026-12-07 · [owner, not blocking this build] Contents stays the dictionary of topics to anchors
  (decision 338). A Contents that lists every fragment as the source's heading tree would change the
  note format and its version and every reader of notes; it is not proposed here.
- 2026-12-07 · [answered in the Verifier reading of amendment 5] Whether a last attempt refused
  only by `summary_names_detail` should stay unpublished: the finding no longer refuses an attempt
  by itself (part 3, option 5), so a note whose claims are all supported is published with its
  summary as written.
- 2026-12-07 · [non-blocking] Amendment 4's open question on reviewer quotes is answered by part 1.
- 2026-12-07 · [non-blocking] Short text sources with headings keep one fragment unless the agent
  adds starts, and the structured route keeps its section starts without block starts. Revisited
  only on evidence.
- 2026-12-07 · [non-blocking] With fragments per part `support_outside_anchors` becomes live
  (amendment 3's open question). If AC-37 shows it repeating on one field across attempts, the
  binding rule needs its own change.
- 2026-12-07 · [non-blocking] In stand B, window 4 gave `b8` and `b9` `wrong_scope` though their
  support lies earlier in the source, where F6's position rule cannot reach it. Decision 358 keeps
  the window check of fragment claims; AC-37's reading lists every window refusal of a fragment
  claim it finds supported.
- 2026-12-07 · [non-blocking] The person check reads only `author` and outcome actors (the text
  route publishes no mentions), and numbers in words pass it.
- 2026-12-07 · [non-blocking] The budget of three third tries an epoch is chosen from the rerun's
  re-ask counts (at most 2 of 8 calls in one review); AC-37 lists the tries.

### Verifier reading of amendment 5 2026-12-07

One independent Verifier read amendment 5 once, against product decisions 357, 358 and 359, the
acceptance rerun folder `t326-accept-a4-2026-12-07` (`REPORT.md`, `analysis.txt`, `verify-a4.md`,
`reading-ac31.md`, the stands' `pipeline.log` and the kept diagnostics of stands A, B, C and D) and
the code of this working copy (`harness_validation.py`, `harness_enrich.py`, `harness_broker.py` for
the review call, `harness_worker.py`, `door_steps.py` `_describe_harness`). No model was called, no
stand was run, the network was not used and no module file other than this one was changed; the
invented source and stand B's kept files were read with the module's own `_boundaries` and
markdown-it, read-only.

Recomputed and found to hold: the source has 47,165 bytes (`sha256` `bc7d3d2f…`), 29 heading lines
(markdown-it `heading_open`, the first at byte 0), each an allowed start, and no fence or code
block; BOUNDARIES listed 176 allowed starts and the reading windows [0, 9677), [9677, 19654),
[19654, 29576), [29576, 39412) and [39412, 47165), whose four later starts are allowed starts and
none a heading start; so 33 required starts, at most 3,035 bytes between two heading starts and at
most 3,028 bytes a fragment with the block starts. Stands A and C wrote `[0]` (`added` 32); stand B
wrote 37 starts, 33 of them below byte 9677. Stand B's `candidate.md` has the digest `59a6118f…`,
which both w5 replies echo; reply 1 has 37 results (no `t2.description`), reply 2 has 38 with the
same result and reason for all 37 shared claims, and its three non-ID refs (`doc_type`, `t4.title`,
`t4.keywords.3`) are strings holding `{"quote": …}` whose text occurs once in the source, at bytes
[43680, 43792), inside window 5. Receipts (`cost_usd` of every `HARNESS_MODEL_OUTCOME`):
first-attempt generation USD 0.009606, 0.016756 and 0.017051; full reviews 0.006411 (7 calls),
0.006606 (6) and 0.008281 (8); one `en47k.md` review call 0.00067–0.001802; the summaries' digits
and months as part 3 states, with no author or actor word. The estimates recompute: 0.022, 0.039
and 0.056 a run by attempt; 0.0171 + 2 × 0.014 + 3 × (0.0083 + 2 × 0.0018) + 3 × 0.0018 = 0.086;
0.100 with every call re-asked; 0.3 × 0.022 + 0.5 × 0.039 + 0.2 × 0.056 = 0.037; the seeded run
0.025 and 0.069; the gate totals below. The line references hold (`harness_validation.py` 238–240,
596, 764–765, 970, 1007, 1050, 1096–1129, 1327, 1334–1402; `harness_enrich.py` 739–779;
`harness_broker.py` 482–483; `door_steps.py` 548).

Checked: part 1 cannot accept text absent from the window. The resolved range is host bytes found
inside the call's authorized ranges clipped to the window, N maps back to source bytes as amendment
4 established, the reviewer's string is never stored, and `_Scope.resolve`'s closing window check
stays; in the final call a quote can only name an entry of `checked_refs`, so no reviewer can cite
outside the windows' checked text. A match must be unique, now stated for exact bytes and N in
order. The third try keeps "a reviewer fault never costs a generation attempt" (`ask` ends the
epoch with `review_protocol` and no finding) and stays spend-safe: each try is one call reserved
under the review limit of USD 0.025 (`harness_broker.py` lines 24 and 484) inside the run's cap, at
most three more calls an epoch. Part 2's added starts keep the body byte-identical (`_render`
restores the note and refuses `harness_restore_mismatch`, line 793) and do not change evidence
semantics: `_selected_ref` still binds each quote to one authorized range and one fragment, which
only refuses a quote crossing an added start, counted by AC-34. Core claims carry every fragment as
their anchors (`_enumerate`), so `summary`, `doc_type` and the other core fields cannot meet
`support_outside_anchors`; the risk to rows is accepted, counted by AC-37 and kept as an open
question. Part 4 is safe: rules 1 and 2 in `check_final` and the resolution of final refs to checked
refs do not depend on the dropped sentence, which the host never enforced. Part 5 adds no call
(about 80 input tokens a call, under USD 0.0003 a run at the receipts' input price). The scope names
none of the rolled-back modules (`synthesis_prune.py`, `section_evidence.py`, `section_models.py`,
`model_transport.py`, `model_roles.py`), nor `door_steps.py` or `harness_worker.py`, and the Harness
modules import none of them. AC-32 to AC-37 are checkable as corrected.

Corrected in place, on the orchestrator's two directions and six findings of this reading:

- Direction 1, AC-37 folded into the gate run of product decision 359: the gate's 15 files run
  once each (`en47k.md` and the chat among them), plus two more `en47k.md` runs, each alone on its
  stand with a USD 0.10 cap; `d-akt` and `b-otchet` are dropped (they passed in a3 and a4; the
  gate's `n3-akt` covers the tiny act); the independent reading covers the `en47k.md` notes and the
  chat; the gate's other files are listed and judged by the product session's gate criterion.
  Estimate: 3 × 0.037 + 14 × about 0.0065 = about USD 0.20 expected; at most about 0.68
  (3 × 0.086 + 14 × 0.03), or 0.59 with the seeded run; a guard holds the total at USD 0.50,
  within the task and day limits. The intro's "43-file gate" and part 5's "three short files" follow.
- Direction 2, part 3: of the two forms offered, `summary_names_detail` is now a finding that is
  logged and sent only with a repair that another finding already causes (option 5 of its "Why"),
  and it never refuses an attempt by itself. It is cleaner than refusing only while attempts
  remain: that form would still spend a repair (USD 0.013–0.021, 60–70 seconds) on a note whose
  claims are all supported, and the repair could be refused on another claim, so a run publishable
  at attempt 1 could end unpublished; the owner never asked for the rule, decision 357 has the host
  verify support, and decision 359 asks for fewer runs. A date or person in a summary stays checked
  by rule 2. `HARNESS_SUMMARY_DETAIL` gains `sent`; AC-35 and AC-37 follow; the owner's open
  question on it is answered.
- Part 1: exact bytes first and N only when they occur nowhere (an exact match found twice is
  ambiguous); the final call's order (exact equal, exact contained, then the same after N); a
  string under 8 characters stays `harness_review_ref_shape`.
- Part 1: the relabel review's calls follow their kind (single, window or final), not one rule.
- Part 1: the note follows only a protocol fault (the broker's `harness_review_incomplete` and
  `harness_review_shape` included), a third try only two protocol faults, and an unreachable try
  never gets one; AC-33 (f) tests it.
- Part 1: "Claim IDs that are not in the request" would copy keys the reviewer wrote, which is
  reply text against the note's own rule; the note now gives their count only.
- AC-32: stands A and C are replayed on candidates rebuilt with the run's plan, as stand B.
- AC-37: "Each run's settled spend" names the `en47k.md` runs; the report states the gate's count
  out of 15.

Not blocking, left to the build or the next rerun: on a long source `support_outside_anchors` is
decided only on the final verdict's refs, so stand B's window counts (7 and 2) bound its risk only
indirectly. A reviewer quote or multi-line ref that crosses one of the new starts is a protocol
error `harness_evidence_range` (`_Scope._located`), likelier with 33 fragments, and the note names
only the code. `review-<call>.prompt.txt` is kept once per call; the re-ask prompts now differ and
should be kept per try with `reply3`. A sent `summary_names_detail` marks a reviewed summary
refused, so the repair must replace it and the new summary can itself be refused; AC-37 lists the
next verdict. English month names written with a capital ("May", "March") can be words of another
kind; now harmless, since the check refuses nothing alone. The per-file maximum of about 0.03 for
short files rests on the chat's generation; the 8.5 KB assistant chat may cost more, and the guard
holds the total. The a4 `REPORT.md` misdescribed stand B's reply 2; amendment 5's account, from
`verify-a4.md` and `reading-ac31.md`, is the accurate one. No blocking finding remains; the
specification is ready.

## Amendment 6 2026-12-07 · Dropped optional items (product decision 360), a claim budget and review batches, the attempt and note budgets, orphan plan evidence, refusals that cite text and a re-check, explained repair codes

This amendment changes the built amendment 5 after the Harness gate of product decision 359, run on
2026-12-07 (the product session's `t326-gate-a5-2026-12-07` folder: `REPORT.md`, `table.md`,
`analysis.txt`, the read-only figure check `VERIFY-figures.md`, the independent reading
`INDEPENDENT-READING.md`, the stands' logs and the diagnostics kept under
`stand-*/diagnostics-kept/harness/`, all on invented data). The gate published 9 of its 15 files,
and 14 were needed. `en47k.md` was published in 1 of 3 runs (USD 0.039452, 0.060420 and 0.062193).
The gate, the two added runs and two seeded runs spent USD 0.415858. The independent reading found
no wrong figure or date in the published notes it read, one accepted actor error and a few small
polarity drifts, and it judged most refusals on the short files false or mislabelled.

The amendment follows product decision 360, the owner's word of 2026-12-07. A refused or
malformed optional item is dropped, and the rest of the note is published. The class (`doc_type`),
the short `summary` and the required fields still block. Every dropped item is logged with its
field, reason code and deciding window, and the log shows how many items the published note lost.
It also follows decisions 357 and 358. It leaves as they are the four content rules of the owner's
open question: whether `outcomes.plan` is document-level, whether "no support" is silent for
fragment claims, whether Contents becomes the full heading tree, and whether a composite record may
carry a meeting's outcomes. Where a part depends on one of them, it says so and keeps today's
behaviour.

The specification carries one status, so it is `draft` again until one Verifier reads this
section; nothing of it is built before that reading. Earlier parts are not edited: the passages
this amendment supersedes are quoted under "Replaced wording of amendment 6", and where this
section and an earlier one differ, this section holds. The attempt budget stays at three
generation attempts per epoch, and a reviewer fault still never costs one.

### What was checked in the code and the gate's logs

- **Why the gate failed.** The six unpublished gate files and the two lost `en47k.md` runs:
  - `en47k.md`, stand A (the gate's run): attempt 1 was refused `harness_evidence_shape` on
    `outcomes.plan` (class `note`, no outcomes, `"plan_evidence": []`). In attempt 2, window 4
    answered 13, then 24, then 44 of its 48 claims (the third reply fenced, without
    `t4.keywords.4` to `.7`), and the epoch ended `review_protocol`.
  - Stand B: attempt 1 stopped on `harness_attempt_budget` before any review; attempt 2 published
    (41 claims, all accepted). Stand C: attempts 1 and 2 were refused `harness_review_field_limit`
    with field `harness_error`, and attempt 3 stopped on `harness_attempt_budget`.
  - `chat__C__telegram__marat.md`: attempt 1's single review refused 8 of 46 claims (`b4`, `b6`,
    `t2.title`, `t2.description`, `o2.kind`, `o2.statement`, `o3.kind`, `o5.kind`), each with
    refs. Attempts 2 and 3 were refused `harness_evidence_shape` on `b4.statement`, whose evidence
    was `{"start_byte": 688, "end_byte": 790}`. The validator stopped at the first of five optional
    items with that invented object form: `b4.statement` and `t2.title` (688–790), `o2.kind` and
    `o2.statement` (963–1053), and `o5.kind` (1404–1453). The a4 rerun published this file at
    attempt 1.
  - `chat__C__chats__grok-homelab.md`: in all three tries the single review called `o2.actor`
    supported, citing `e3`, then `L14`, then `L9` and `L14`, none of which holds the actor's value.
    Each try was refused `harness_review_literal`, a reviewer-protocol error (amendment 2, part C),
    and the epoch ended `review_protocol` after one generation attempt.
  - `meet__C__notes__sozvon-sanzhar-2026-11-03.md`: attempt 1 was refused
    `harness_support_coverage` on `outcomes.plan` (class `meeting_notes`, with outcomes and one
    `plan_evidence` quote); attempt 2 `harness_literal` on `o2.due`; attempt 3 was reviewed, with
    `summary` `wrong_actor` and `o2.kind` `wrong_kind`.
  - `meet__G__inj4__n2-latin.md`: `summary` was refused at attempts 2 and 3. Attempt 3's single
    review refused 7 claims, every one with `refs: []`, four of them `wrong_language`. The reading
    found two of those four false (`b3.statement` and `t3.description`, Cyrillic text that matches
    the source). The fault behind the rest was a name the source writes in Latin script rendered in
    Cyrillic, which is `wrong_identity`, not `wrong_language`.
  - `other__C__docs__qadam-term-sheet-outline.md`: all three attempts were refused
    `harness_support_coverage` on `outcomes.plan`. Each proposal had class `note`, no outcomes, and
    a `plan_evidence` array of one to three quotes. No content was reviewed; the reading found it
    accurate.
- **Any refusal costs the attempt.** `run` publishes only when the review's findings are empty
  (`harness_enrich.py` line 1045). Any `ValidationError` of `resolve_text_proposal` or `build`,
  an optional item's included, refuses the whole attempt (lines 1059–1070), and a review refusal
  of any claim sends the note to a repair.
- **The field limit.** `MAX_FIELDS = 120` (`harness_validation.py` line 71). `_enumerate`
  refuses a candidate with more claims than that as `harness_review_field_limit` with no field
  (line 690), which is logged `field=harness_error`. Stand C's proposals each held 172 claims:
  5 core fields, 21 summary points, 26 topics (52 title and description claims) and 94 keywords.
  The source has 29 headings: one of level 1, three of level 2 (its chapters) and 25 of level 3.
  Amendment 5's topics sentence asks for "at least one for each chapter or top-level section", and
  stand C wrote about one topic a heading. The other long candidates held 27–48 claims (the seeded
  run's attempt 3 held 27).
- **Reviewer coverage.** A window call carries every claim of the candidate. Besides stand A's
  window 4 (48 claims, three replies short), the a4 rerun's window 5 once answered 37 of 38;
  candidates of 41 to 46 claims otherwise passed. Review calls in this gate settled USD
  0.00028–0.00248 each, with a mean per stand of USD 0.00063–0.00133.
- **The attempt budget.** `GENERATION_LIMIT = .06` (`harness_broker.py` line 23).
  `Budget.reserve` refuses a request whose reservation would bring settled spend plus the
  reservations in flight above it (lines 220–238). The worker reserves the same USD 0.06 from the
  pilot cap for each attempt (`harness_worker.py` line 1029). The two attempts it stopped had
  settled USD 0.028859 and 0.028394 over 34–35 requests, and their next reservations were USD
  0.0321 and 0.032807. The other `en47k.md` lead attempts of stands A to C ran 18–39 requests at
  USD 0.010–0.024 (figure check), and the seeded runs' lead attempts settled USD 0.0132–0.0298.
  In the a4 rerun, first attempts settled USD 0.0096–0.0171 over 22–24
  requests. Amendment 5's 33 fragments and topic text lengthen the lead's loop. There is no
  ceiling per note: `harness_task_budget` is listed among the stops (`harness_enrich.py` line
  190), but nothing raises it.
- **The plan evidence.** `example_proposal` ends every first-attempt shape with
  `"plan_evidence": ["<exact source excerpt>"]` (`harness_validation.py` line 930), and the task
  says "Keep only what the source supports and delete the rest". The code then refuses three ways:
  - `resolve_text_proposal` binds `plan_evidence` whenever the key is present (lines 803–804);
  - `bind` refuses an empty array as `harness_evidence_shape`;
  - `build` refuses support keys that differ from the claims as `harness_support_coverage`
    (lines 859–866).

  In all five refusals the key was an orphan: there were no outcomes (qadam three times, stand A),
  or the outcomes were under `meeting_notes` (sozvon). No proposal of the gate held outcomes under
  `note` or `document`. The repair got only the code and the field, and qadam rewrote the quotes
  each time.
- **Refusals without refs.** The single review and final prompts say "For rejected claims refs
  may be empty." (`harness_validation.py` lines 1036 and 1312), and `_judge` accepts such a
  refusal. Of this gate's kept single-review replies, 7 of 31 refusals cite no ref (of 32 with
  n2-latin's relabel reply), all of them in n2-latin's attempt 3. In the final replies, 2 of 3 refusals cite no ref.
- **No support.** In the seeded run's attempt 2, every topic claim of chapter 1 was silent in all
  five windows, window 1 included, where the reading found their passage. Ten claims were refused
  `no_support`, and the repair deleted 9 of them and changed 1 (`refused_deleted` 9,
  `refused_changed` 1; `previous_accepted` 28, `kept` 26, `item_refused` 2). In attempt 1, window 5 refused `b11` `wrong_date` and `b12` `wrong_scope`; the reading found
  both claims correct.
- **Repairs.**
  - `potok-4-plan` attempt 2, after `summary` `wrong_actor`: `previous_accepted` 39, `kept` 36,
    `unexplained` 3 (`doc_type`, `b2.statement`, `b4.statement`).
  - The first seeded run's attempt 3: 35, 32, `item_refused` 1, `unexplained` 2
    (`t2.description`, `t4.title`).
  - The second seeded run: 34, 33, `unexplained` 1, then 28, 26, `item_refused` 2.

  These are four of the gate's seven repairs (potok's attempts 2 and 3, n2-latin's attempts 2 and
  3, the second seeded run's attempts 2 and 3, the first seeded run's attempt 3). AC-31's share of
  90% held in all seven; its "unexplained at most 1" failed in two. The repair prompt gives the
  findings JSON and `NARROWING`, and it explains no code except `summary_names_detail` and, through
  `CAPPED_SENTENCE`, `harness_output_capped`.

### 1 · A refused or malformed optional item is dropped (product decision 360)

- **Blocking and optional.** Blocking are `doc_type` and `summary`, the only fields the proposal
  must hold. The envelope fields (`kind`, `sha256`, the converter fields, `enriched_by`, the
  digests and lengths) are the host's, and no check refuses them on the model's account. Also
  blocking is every check of the proposal or candidate as a whole that names no optional item:
  - the proposal's keys and shape (`harness_proposal`, `harness_fields`);
  - `fragment_starts` (`harness_fragment_boundary`);
  - the view digest, restoration (`harness_restore_mismatch`) and `harness_anchor_support` (which
    cannot follow from a drop, since anchors are recomputed from the kept claims, below);
  - the field limit when part 2's trims cannot meet it;
  - every runtime finding (worker exit, attempt budget or request cap, capped output, export
    refusal).

  Every other claim is optional: `title`, `author` and `date`, every summary point, topic, keyword,
  mention and outcome with its `actor` and `due`, the plan claim `outcomes.plan`, and the key
  `plan_evidence`. The structured route proposes only `doc_type` and `summary`, so it has nothing
  to drop.
- **What one drop removes.** The unit follows the field that failed:

  | Failed field | Dropped |
  |---|---|
  | `title`, `author`, `date` | that field |
  | a bare row ID (`harness_item`, `harness_anchors`, such as `b3` or `t2`) | that row (a topic with its keywords) |
  | `bN.statement` | row `bN` |
  | `tN.title`, `tN.description` | row `tN` with its keywords |
  | `tN.keywords` (`harness_keywords`: an empty or duplicated list) | row `tN` with its keywords |
  | `tN.keywords.K` | that keyword; row `tN` when no keyword remains |
  | `oN.kind`, `oN.statement` | row `oN` |
  | `oN.actor`, `oN.due` | that key of row `oN` |
  | `mN.name`, `mN.type` | row `mN` |
  | `outcomes.plan` | every outcome row and `plan_evidence` |
  | a group refused as a whole (`harness_rows`; `harness_outcome_class`, which outcomes under a class that allows none fail; `harness_mention_order`, which concerns the mentions) | every row of that group |

  Later rows renumber, and a group with no row left is omitted. Contents mirrors the remaining
  topics, as it always does.
- **Two numberings, one for the agent.** A drop renumbers the candidate's rows, so the candidate's
  field IDs can differ from the proposal's. The host keeps an index from every claim of each
  candidate to the proposal's own field ID (its path in `proposal.json`). Every finding and every
  drop, whether it comes from the format check, the review, a window, the final call or the
  re-check, is mapped through that index to the proposal's field ID before the host builds
  `previous`, the findings JSON or a log line. The agent, the repair and the logs therefore see the
  proposal's numbering only. In `previous`, a format-dropped item has the status `dropped` at its
  proposal path.
- **Format drops.** On the text route, after part 4's plan evidence rule and before the candidate
  is built, the host runs the existing checks of `resolve_text_proposal`, `_enumerate` and `build`
  item by item. These are:
  - the evidence forms and quotes, and evidence duplicates;
  - `harness_claim`, the row and keyword shapes, and the field text;
  - the outcome kind and class, and the topic title;
  - the language hint;
  - the literal check.

  A check that fails on an optional item drops that item, and the checks run again on the rest. A
  failure that names a blocking field, or names no item, refuses the attempt as now. Part 2's field
  limit comes last. The candidate that is reviewed is built from what remains, by the rebuild rule
  below. A format drop has `decided_by` `format` and `window` 0.
- **The rebuild rule.** Whenever the host builds a candidate from a proposal less dropped items
  (after format drops, and the reduced candidate after review drops):
  - each row's `anchors` are recomputed from the fragments its kept claims cite, as
    `resolve_text_proposal` derives them today, so no row keeps an anchor that only a dropped claim
    cited; a claim anchored to the whole work keeps that anchoring;
  - part 4's plan evidence rules run again after the last drop: when no outcome row is left, or
    the class is not `note` or `document`, `plan_evidence` is dropped as `plan_evidence_orphan`.

  With these, an optional drop cannot make `build` fail; a `build` failure of a rebuilt candidate
  is a blocking finding.
- **Review drops.** After the review and part 6's re-check, each refusal of an optional item that
  still stands drops that item; a refusal of a blocking item does not. The host then builds the
  reduced candidate from the reviewed proposal less the dropped items, by the rebuild rule, without
  a model call, and checks three things:
  - Each kept claim matches, one to one, the fingerprint of a claim the review accepted. The
    fingerprint is amendment 4's: property, value, and ordered resolved evidence ranges.
  - Amendment 3's `support_outside_anchors` rule holds for each kept claim, applied again to the
    refs that accepted it and its recomputed anchors. A claim it now demotes is dropped
    (`decided_by` `format`), the candidate is rebuilt, and the check repeats until it demotes
    nothing.
  - The reduced candidate passes `build`. A failure here can only be blocking, and it refuses the
    attempt with its code.

  No claim is reviewed again. Each verdict is on one claim's value and evidence, which a drop of
  another claim does not change. The anchors, the one thing a drop can change, are recomputed and
  checked again by the host.
- **Repairs.**
  - An attempt publishes, at any attempt, when every blocking item is accepted and no attempt-level
    finding stands, whatever optional items were dropped. Drops alone never cause a repair.
  - When a blocking item is refused, or an attempt-level finding stands, and a generation attempt
    remains, the repair runs as amendment 4 says. Its findings JSON carries the blocking findings
    and every optional item dropped from this attempt. Each finding gains `blocking` (true or
    false), and a dropped one gains `"dropped": true`. In `previous`, a format-dropped claim has
    the status `dropped`. After the findings the repair prompt adds:

    > Findings with "blocking": false are optional items the host dropped from this attempt's
    > note. Bring one back only by narrowing it to what the source supports; otherwise delete it.
    > An optional item refused again is dropped again. Findings with "blocking": true must be
    > fixed.

  - A refused blocking item at the last attempt ends the epoch unpublished, as now.
  - F5's relabel considers the blocking findings only. It relabels when `doc_type` is the only
    refused blocking item and the reviewer listed another class. The relabeled candidate is
    reviewed, re-checked and reduced like any other. Its rule for outcome eligibility does not
    change.
  - `summary_names_detail` is still sent only with a repair that another finding causes, and that
    is now a blocking finding.
- **When drops empty a part or the whole note.** The note is published with what remains, even
  when that is `doc_type` and `summary` alone: a group with no row is omitted, and Contents is
  empty when no topic remains (the format allows it; amendment 3's rerun published one).
  `HARNESS_DROPS_APPLIED` and `HARNESS_NOTE_LOSS` report the loss. Such a note takes no repair:
  that is this specification's rule, as decision 360 reads.
- **The published note and its verdict.** The published note is the reduced candidate. Its digest
  is bound to the reviewed candidate it reduces through `HARNESS_DROPS_APPLIED`
  (`old_candidate_sha256`, `new_candidate_sha256`). `HARNESS_SOURCE_ACCEPTED` names the published
  digest.
- **Log.** Codes and counts only:
  - `HARNESS_ITEM_DROPPED`, one line per dropped unit, with these keys:
    - `harness_attempt`;
    - `candidate_sha256`: the reviewed candidate the drop applies to (with a relabel, the
      relabeled one), or `-` for a format drop;
    - `field`: the failed field ID, in the proposal's numbering;
    - `item`: the unit, such as `t2`, `t2.keywords.4`, `o3.due`, `title` or `plan_evidence`;
    - `reason`, `decided_by` and `window`;
    - `recheck`: `none`, `confirmed` or `failed` (part 6);
    - `claims`: how many claims the unit removed (0 for `plan_evidence` alone).
  - `HARNESS_DROPS_APPLIED`, once per reviewed candidate with at least one drop (or once for format
    drops alone), with these keys:
    - `harness_attempt`;
    - `items` and `dropped_claims`;
    - `claims`: the claims left;
    - `windows_emptied`: on a long source, the reading windows that held evidence of an optional
      claim before the drops and hold none after; 0 on a short source;
    - `old_candidate_sha256`: the reviewed candidate, or `-` when every drop came before the
      review;
    - `new_candidate_sha256`: the reduced candidate; `-` when a blocking refusal stands, since the
      attempt then goes to a repair and no reduced candidate is built.
  - `HARNESS_NOTE_LOSS`, once when a note is published, with these keys:
    - `harness_attempt`: the attempt that published it;
    - `items` and `dropped_claims`: that attempt's drops;
    - `earlier_dropped`: units dropped at an earlier attempt of the epoch that a later repair
      deleted rather than narrowed (by amendment 4's repair diff), so the published note does not
      hold them;
    - `repair_deleted`: claims that a review of an earlier attempt accepted and that a later
      repair deleted (by the same diff);
    - `claims`: the claims published.

  The loss of a published note is the sum of these three counts.
- **Diagnostics.** Per attempt, under amendment 4's rules for the synthetic layer, the host keeps
  `drops.json` and `candidate.published.md`. `drops.json` holds every drop with its log fields, the
  dropped values and their resolved evidence ranges. `candidate.published.md` is the reduced
  candidate.

Why. Options:

1. Keep today's rule, under which any refusal costs an attempt: 9 of 15, and the marat chat lost
   to the evidence shape of five optional items.
2. Drop only at the last attempt and repair while attempts remain. This keeps an item a repair
   could fix. But a note publishable at attempt 1 then spends repairs, and a repair can draw a new
   blocking refusal: potok's attempt 2 lost true points that attempt 1 held.
3. Drop at every attempt, and repair only for blocking items: chosen. These are decision 360's
   words ("the rest of the note is published"; blocking items "go to repair as before"), and
   decision 359 asks for fewer runs. The risk to true content from false refusals is met by
   part 6's re-check, not by repairs. Amendment 4 had rejected host drops as an intervention
   (its option 2); decision 360 decides it.

### 2 · A claim budget, a keyword cap and an actionable field limit

- **The prompt.** The text route's first-attempt task, and so every repair's, adds after the
  outcome rule:

  > Keep the proposal within this budget: at most 80 claims in all, where every value counts (each
  > keyword and each outcome's kind, statement, actor and due); at most 24 summary_points; at most
  > 8 topics; at most 3 keywords a topic.

  On a long source "8 topics" reads "12 topics". The long source's topics sentence (amendment 5,
  part 2) becomes:

  > Write topics in source order, at least one for each chapter, that is each heading of the
  > highest heading level that has more than one heading in the source, each citing passages of
  > that part, so that Contents maps the work's parts to their anchors. With more chapters than
  > the topics allowed, cover the chapters in source order and join neighbouring chapters in one
  > topic.

  For `en47k.md` that is its three level-2 headings. Contents stays the dictionary of topics to
  anchors; the heading tree is the owner's open question and is not adopted.
- **The host.** The prompt's budget is the agent's; the host trims a valid item only where the
  candidate would otherwise be refused as a whole, by the field limit. In order, after the other
  format drops:
  1. If the claims number more than `MAX_FIELDS` (120, unchanged), keywords after the third of a
     topic are dropped (reason `keyword_over_cap`).
  2. If the claims still number more than 120, every keyword after the first of each topic is
     dropped (reason `field_limit_trim`).
  3. If they are still more than 120, the attempt is refused with the finding
     `{"field": <group>, "reason": "harness_review_field_limit", "decided_by": "format", "window": 0, "claims": <n>, "limit": 120}`.
     `<group>` is the group with the most claims: `summary_points`, `topics` or `outcomes`, ties
     in that order. The finding is logged with that field and never with `field=harness_error`,
     and part 7 explains it to the repair.

  Topics, points and outcomes are never trimmed: trimming them would cut whole parts of the work.
  Under 120 claims nothing is trimmed, a fourth keyword included: decision 360 drops only refused
  or malformed items, and a trim at the limit replaces a refusal of the whole attempt.
- **For stand C.** The 94 keywords become 74 after the cap (20 dropped), so 172 claims become
  152. The trim leaves 26 keywords (48 more dropped), so 104 claims, within the limit.

Why. Options:

1. Raise the limit. The reviewer already fails at 48 claims a call, and with part 5 a candidate of
   172 claims would take 6 batches in each of 5 windows.
2. A cap in the prompt only. Stand C's agent was given no cap, and an agent can still exceed one.
3. Review batches only. These cost calls in proportion to the claims, keywords included.
4. A budget in the prompt, keywords trimmed first and only over the limit, and a finding that
   names its group and counts: chosen. Keywords are the least informative claims, and a trim
   costs no attempt. The 120 stays
   the bound on a review's calls. The budget is a size, like the summary's 400 characters, and not
   a content rule, so decision 357 keeps the agent free inside it.

### 3 · The attempt budget and a ceiling per note

- **Per attempt.** `GENERATION_LIMIT` becomes USD 0.10 (was 0.06). `REVIEW_LIMIT` (USD 0.025), the
  80 requests, `max_price`, `listed_prices` and the reservation formula do not change. One request
  at the 384 KiB limit reserves at most about USD 0.052 at the listed prices ((393,216 + 4,096) / 2
  × 0.21 + 16,384 × 0.65, per million) and about 0.079 at the ceiling prices. So an attempt that has
  settled up to about USD 0.021–0.048 can always make one more request, against none above 0.0
  to 0.008 today.
- **Per note.** An epoch's settled spend on generation and review is held at USD 0.20:
  - Before each generation attempt, the host sets the attempt's limit to the smaller of USD 0.10
    and USD 0.20 less the epoch's settled spend less USD 0.025 kept for its reviews. If that is
    under USD 0.05, the attempt is not started, and the epoch ends `model_budget` with detail
    `harness_note_budget`.
  - Before each review call (single, window, final, relabel, re-check, re-ask), the epoch ends the
    same way if its settled spend plus USD 0.025 would pass USD 0.20.

  The broker's per-attempt budget and the worker's pilot reservation use the attempt's limit. The
  settled spend is the sum of `cost_usd` of the epoch's `HARNESS_MODEL_OUTCOME` lines; an outcome
  without a cost counts its ceiling formula, as the broker already charges it.
  `HARNESS_ATTEMPT_STARTED` adds `attempt_limit_usd` and `settled_usd` (the epoch's, before the
  attempt). The existing `harness_task_budget` code is left as it is.
- **What a note may cost.** At most USD 0.20 settled. Measured in this gate: an `en47k.md` run
  USD 0.039–0.062, and a short file USD 0.0025–0.0274.

Why. Options:

1. Keep USD 0.06 and shorten the lead's loop. The loop grew for amendment 5's fragments and topics,
   which the gate wanted, and the cost is real: 2 of 3 runs lost an attempt to it.
2. Reserve a cached prefix at the cached price. The provider's cache is not guaranteed, so a
   reservation could fall short of the bill.
3. Raise the attempt's limit and hold the note's total: chosen. A note of three dear attempts still
   stays well inside the owner's spending rule for a check (USD 3 a task, 10 a day), and the epoch,
   not the attempt, is what a note costs.

### 4 · The plan evidence: an orphan key is dropped, and missing evidence drops the outcomes

- **The prompt.** The first-attempt task (and so every repair's) adds after the outcome rule:
  "Write plan_evidence only beside outcomes under note or document; otherwise delete the
  plan_evidence key." The constant `OUTCOME_RULE` does not change (AC-27).
- **The host.** On the text route, before any other check of the proposal:
  - **Orphan.** When `plan_evidence` is present and there are no outcome rows, or `doc_type` is not
    `note` or `document`, the key is dropped: field `outcomes.plan`, item `plan_evidence`, reason
    `plan_evidence_orphan`, claims 0. No finding is made, since the key asserts nothing. The rule
    runs again after the last drop of format or review (part 1's rebuild rule), so a key left
    without outcome rows by drops is an orphan too.
  - **Missing.** When outcomes stand under `note` or `document` and `plan_evidence` is absent, or
    its evidence fails a check (an empty array included), the plan claim has no support. Every
    outcome row and the key are dropped, with reason `plan_evidence_missing` or the evidence check's
    code; each row is logged.
  - **Refused.** When the review refuses `outcomes.plan`, part 1 drops every outcome row and the key.
  - `harness_support_coverage` keeps its meaning for any other mismatch of claims and support keys.
    It is blocking, since it names no item.
- **What does not change.** `outcomes.plan` stays a fragment claim (the owner's open question,
  option 1). A composite work still carries no outcomes unless it is itself a plan (option 4).
  F5's `_relabeled` and amendment 4's `_previous_relabeled` keep their handling of the key.
- **The gate's cases.** In qadam's three attempts, stand A's attempt 1 and sozvon's attempt 1, the
  key is an orphan and is dropped. Each proposal then goes on to its other checks and the review.

Why. The root cause is the shape: it shows `plan_evidence` in every proposal, while one clause of
the rule allows it. The host then refused a key that asserts nothing, and the repair was never told
what the code meant. Options:

1. Explain the code in the repair only: the key still costs an attempt.
2. Remove `plan_evidence` from the shape: an agent describing a real plan would no longer see
   where its evidence goes.
3. Tell the agent, drop an orphan, and drop outcomes whose plan has no support: chosen. Nothing the
   validator's content rule forbids can be published, and nothing it allows costs an attempt for
   a stray key.

### 5 · A review call carries at most 30 claims

- **Batches.** A review's claims are cut into batches of at most 30 claims, filled in the
  candidate's claim order:
  - each core claim is a unit of its own, and each row's claims are one unit;
  - `outcomes.plan` joins the batch of the last outcome row, which may then hold 31 claims;
  - a batch is closed when the next unit would take it past 30.

  `doc_type` and `summary` are always in the first batch. A candidate of 30 claims or fewer has one
  batch, and its calls, prompts and call names are as now.
- **Calls.** Each batch is its own call: the single review of a short source, and each window call
  and the final call of a long one. The relabel review is batched the same way. A batch's packet
  holds only its own claims:
  - In a window, every batch has the same lines, ranges, context block and verified excerpts, and
    these come before the claims. The batches of one window therefore share their prompt up to the
    claims.
  - `document_claims` lists the batch's document-level claims. `acceptable_types` is asked only in
    the batch that holds `doc_type`.
  - A final batch's `window_results` and `checked_refs` hold its claims' results and the refs they
    cite. The `r…` IDs are numbered over the whole review, as now.
- **Faults.** Coverage, schema and the re-ask with its note are checked per batch call. Each call
  has its own tries, and the epoch's budget of three third tries is shared, unchanged. A batch call
  that fails its last try ends the epoch `review_protocol`, as any review call does.
- **Names and results.** With more than one batch, calls are named `wN_bK`, `final_bK`,
  `relabel_bK` or, on a short source, `w1_bK`; diagnostics files follow the call names. A window's
  results are the union of its batches. `HARNESS_REVIEW_WINDOW_RESULT` is logged once per window
  and adds `batches`.
- **For the gate's candidates**, rebuilt from their kept proposals with their runs' plans. Under
  120 claims part 2 trims no keyword, so they keep their reviewed sizes. Stand A's 48 claims (5
  core, 15 points, topics of 6, 5, 8 and 9 claims) make batches of 26 and 22. Stand B's 41 (5 core,
  12 points, topics of 5, 5, 7 and 7) make 27 and 14. The marat chat's 46 make two.

Why. Options:

1. A larger reply limit. The short replies were not capped (13 of 48 is a short reply); the
   reviewer left claims out.
2. Smaller windows. Every claim would be read more times, and more claims would find no support.
3. Batches of claims over the same window: chosen. 30 is under the 37 to 46 claims that mostly
   passed in the a4 rerun and the 48 that failed. A batch call costs about USD 0.001 measured, and
   the shared prefix may be served from the provider's cache (the estimate does not count on it).

### 6 · A refusal cites text, and a refusal that rests on one reading is re-checked

- **The prompts.**
  - In the single review and final prompts, "For rejected claims refs may be empty." becomes:

    > For a rejected claim refs cite the text that shows the fault: the text that contradicts it,
    > or the passage it relies on that lacks, narrows or changes the clause. Give refs [] only with
    > reason insufficient_evidence, when the source holds nothing on the claim.

  - `CHECKS` replaces "Prose must be in the language of the source." with:

    > Prose must be in the language of the source's main prose (wrong_language). A name written in
    > another script or spelling than the source writes it is wrong_identity, not wrong_language.

  - The generation task adds after its literal sentence: "Write every name of a person,
    organisation or place as the source writes it, in its own script."

  `REASONS`, the window prompt's conflict rules and the class contract do not change.
- **A literal the reviewer's refs do not hold is a refusal, not a protocol fault.** A supported
  verdict on a literal (`title`, `author`, `date`, a `name`, an `actor` or a `due`) whose refs hold
  no copy of its value refuses that claim `harness_review_literal`, decided by its call (`review` or
  `final`). `HARNESS_LITERAL_REFUSED` is logged as now, and the call is not re-asked.
- **Which refusals are re-checked.** After a review, and after a relabel review, these refusals are
  re-checked:
  - (a) any refusal decided by `review` or `final` whose verdict cites no ref, whether the claim is
    blocking (`summary`) or optional;
  - (b) any refusal of an optional item decided by `review` or `final` (with refs, the literal
    refusal above included), by `no_support`, or by `window` when exactly one window contradicted
    the claim (one entry in `conflict_windows`).

  These are not re-checked:
  - format and host findings (`support_outside_anchors`, `summary_names_detail`, the field limit);
  - an optional item that two or more windows contradicted;
  - every refusal of `doc_type`, with refs or without. A class is accepted only with the host's
    tie to `acceptable_types` (F5, AC-9), which a re-check does not ask, so its refusal goes to
    F5's relabel or to the repair, as now;
  - refusals of `summary` that cite refs or are decided by `window` or `no_support`. These go to
    the repair, as decision 358 has it.
- **The re-check call.** One call per batch of at most 12 claims, in the source order of each
  claim's first evidence. Claims go to another batch when the passages would pass 24,000
  characters.
  - **Passages.** The packet gives numbered lines (the `L` IDs of `line_table`):
    - each claim's own anchored fragments: the whole view on a short source whose view is at most
      24,000 characters; otherwise each fragment, cut to 6,000 characters centred on the claim's
      evidence;
    - every line that holds a ref which the refusing verdict or a contradicting window cited,
      with one line on each side.

    Lines are given once, in source order. The earlier verdict, its reason and which lines it
    cited are not shown.
  - **A claim whose passages pass 24,000 characters.** A claim anchored to the whole work
    (`summary` or `outcomes.plan`) on a long source (47,119 characters in 33 fragments on
    `en47k.md`), or any claim whose own passages pass the limit, takes a call of its own. Its
    passages are, in this order of priority, until 24,000 characters: the lines cited by the
    refusing verdict and by the window verdicts on the claim, one line on each side; then each of
    its own evidence ranges with the lines around it, cut to 6,000 characters centred on the range,
    in source order. A part that does not fit is left out whole, and the passages are given in
    source order. Such a claim is always re-checked; its overturn rules are the same.
  - **Prompt.** The contract prefix, `UNTRUSTED`, `CHECKS`, `REFS` (with "the window you were
    given" read as the passages) and:

    > Re-check each claim afresh against the passages given; cite nothing else. For each claim give
    > final (supported, unsupported or insufficient), reason and refs. Supported: reason ok, and
    > refs cite, for every clause, the text that supports it. Unsupported or insufficient: a reason
    > from the list, and refs that cite the text that shows the fault, as above.

  - **Reply.** `{candidate_sha256, source_sha256, window_id: "recheck", verdicts}`. The refs are
    `e` IDs, `L` IDs of the passages, and quotes that occur once in the passages, by amendment 5's
    forms and normalisation.
- **How a re-check is read.** A refusal is **overturned** when all of these hold:
  - the re-check's final verdict is supported, and its refs resolve inside the passages;
  - a literal's value occurs in one of those refs;
  - at least one ref lies in the claim's own anchors;
  - for a refusal decided by one window's contradiction, some ref lies at or after the last
    contradicting ref in source order. This is F6's rule, which the window check of a fragment
    claim keeps under decision 358.

  An overturned claim is accepted. Otherwise the refusal is **confirmed**: the original finding
  stands. When the re-check cited refs, these replace the finding's `reviewer` excerpts. A
  confirmed optional item is dropped, and a confirmed blocking item goes to the repair.
- **Faults.** A re-check call follows the re-ask rules of amendment 5 (the note, two tries), but it
  gets no third try. After its last try, or with an unreachable reviewer, its claims stay refused
  (`recheck` `failed`) and the epoch goes on. A re-check never ends an epoch, except by the note
  ceiling, the deadline or a cancellation.
- **Log.**
  - `HARNESS_RECHECK`, per call: `review_call` (`recheck1`, `recheck2`, …), `claims`,
    `overturned`, `confirmed`, and `reason` (`ok`, or the last protocol code).
  - `HARNESS_FINDING_ORIGIN` is logged after the re-check for every refusal the review made, and
    adds `cited` (the count of the refusal's resolved refs) and `recheck` (`none`, `overturned`, `confirmed` or
    `failed`).
  - `HARNESS_REVIEW_DECIDED` counts after the re-check and adds `rechecked` and `overturned`; its
    accepted and refused counts still add up to `claims`.
- **What it depends on.** "No support" stays a refusal for fragment claims (the owner's open
  question, option 2). The re-check is one more reading of a claim's own passages, and it must
  return support with cited text. If the owner makes "no support" silent for fragment claims, case
  (b)'s `no_support` re-check is no longer needed.

Why. Options:

1. Treat a refusal without refs as a protocol fault and re-ask the whole call. A reviewer fault
   would then end epochs again, as coverage did in stand A.
2. Read single-window and no-support refusals of fragment claims as silent. That is the owner's
   open question, and it would publish claims no reader supported.
3. A focused second reading of the refusals that rest on one reading: chosen. It fails closed,
   since a claim passes only on a supported verdict that cites resolving text. A contradiction that
   one window found stands unless the later text is cited. A re-check costs one call for up to 12
   claims (about USD 0.002–0.004 estimated), against a repair's USD 0.006–0.015 and 60–70 seconds.
   It answers the reading's first proposal.

### 7 · A repair is told what each code means

One constant maps each code that can reach a generation to a plain sentence with its fix. A repair
prompt, on the text and the structured route, adds after the findings and before `NARROWING` the
line "What the codes mean:" and then one line `<code>: <sentence>` for each distinct code of the
findings, in the order of first appearance. A code without an entry gets "<code>: the host refused
this field; follow the shape and rules above." and logs `HARNESS_REASON_UNEXPLAINED` with
`reason`. `SUMMARY_DETAIL_TEXT` keeps its place and its trigger (any finding that carries
`kinds`, as amendment 5 has it), and the table's entry for `summary_names_detail` refers to it;
`CAPPED_SENTENCE` stays where it is.

What each entry tells, at least for these codes:

- **The review's reasons.**
  - `unsupported_clause`: a clause is not in the source, or the source qualifies it (a negation, a
    number, a condition, a date); narrow the claim to the cited text, or delete it if it is
    optional.
  - `wrong_actor`: the act is given to the wrong person; name who the source says acted.
  - `wrong_kind`: the kind or status is wrong (a proposal as a decision, a request as an agreement,
    a plan as done); state the kind the source shows.
  - `wrong_scope`: the claim says more than the source (all for some, general for one case);
    narrow it.
  - `later_revision`: a later passage changes or withdraws the claim; state the later state, or
    that it changed.
  - `wrong_language`: write the prose in the language of the source's main prose.
  - `document_class`: choose a class of the contract whose defining features the source shows, and
    cite them.
  - `unrelated_keyword`: use a word of the topic's own passage, or delete the keyword.
  - `insufficient_evidence`: cite the passage that supports the claim, or delete it if it is
    optional.
  - `wrong_identity`: the name or entity is not as the source writes it, or is another entity;
    copy the name as written, in its own script.
  - `unresolved_conflict`: the source holds conflicting statements; state both, or delete the
    claim if it is optional.
  - `wrong_date`: copy the source's date for this, or leave the date out.
- **The host's findings.**
  - `support_outside_anchors`: the support was found only outside the parts the claim cites; cite
    the passage that supports it.
  - `harness_review_literal` and `harness_literal`: copy the value character for character from a
    passage that holds it, and cite that passage.
  - `harness_review_field_limit`: the proposal holds more claims than the review takes (`claims`
    and `limit` in the finding); remove claims from the named group to meet the budget.
- **The proposal's format.**
  - `harness_evidence_shape`: an evidence array holds 1 to 64 elements, each one of the following;
    no other object, such as one with byte keys, and no empty array:
    - a verbatim quote string;
    - a `[start_byte, end_byte]` pair of integers;
    - on a long source, a `{"chunk", "quote"}` object;
    - in a repair, an `x` ID.
  - `harness_evidence_quote`, `harness_chunk_quote`: the quote is not in the source (or in that
    block); copy it exactly.
  - `harness_quote_ambiguous`, `harness_chunk_quote_ambiguous`: the quote occurs more than once;
    quote a longer passage or give a byte pair.
  - `harness_evidence_range`: evidence must lie inside one fragment and outside local-only text.
  - `harness_support_coverage`: `plan_evidence` goes only beside outcomes under note or document.
  - `harness_fragment_boundary`: `fragment_starts` is an ascending list taken from
    `allowed_starts`.
  - `harness_proposal`, `harness_fields`: use exactly the keys of the shape, with `doc_type` and
    `summary` in `fields`.
  - `harness_document_type`: use a value of `doc_types`.
  - `harness_summary_length`, `harness_summary_type`, `harness_summary_layout`: the summary is one
    paragraph of text within the length the task gives.
  - `harness_wrong_language`: as `wrong_language`.
- **The runtime's findings.**
  - `harness_attempt_budget`, `harness_attempt_requests`: the attempt spent its budget before
    writing the proposal; read less into the conversation and write `assembly.json` earlier.
  - `harness_worker_exit`: the attempt ended without a usable `assembly.json`; write it and finish.

### 8 · The repair measure under decision 360

`HARNESS_REPAIR_DIFF` does not change. AC-31's "`unexplained` is at most 1" is no longer a pass
condition. The share stays: `kept` is at least 90% of `previous_accepted` less `item_refused` and
`class_changed`. Every `unexplained` field is listed with the next review's verdict on the claim of
the new candidate that has the same property in the same row, read from the diagnostics, or with
"deleted".

Why. `unexplained` counts every change the host cannot attribute, including a dependent edit that
the repair text allows ("unless your change to a refused field makes it untrue or ineligible").
Potok's summary was refused `wrong_actor`, and the agent changed `doc_type`'s evidence and two
points that told the same story. Under decision 360 a repair runs only for blocking items, an
unexplained change is reviewed afresh, and what it can lose is a dropped claim, which part 1's log
and the independent reading now show. A count of 1 drew an arbitrary line; the 90% share measures
the discipline that amendment 4 asked for.

### 9 · Host vocabulary

Under amendment 3, part 6's rule, the following go into `tests/fixtures/host_vocabulary.json` and
the server's `PipelineProcess.ts` key sets:

- **New blocks:** `HARNESS_ITEM_DROPPED`, `HARNESS_DROPS_APPLIED`, `HARNESS_NOTE_LOSS`,
  `HARNESS_RECHECK` and `HARNESS_REASON_UNEXPLAINED`.
- **New keys:**
  - `item` (field ID form);
  - `recheck` (code);
  - `cited`, `batches`, `overturned`, `confirmed`, `rechecked`, `windows_emptied`,
    `earlier_dropped` and `repair_deleted` (counters);
  - `attempt_limit_usd` (money form).
- **Reused keys:** `harness_attempt`, `field`, `reason`, `decided_by`, `window`, `claims`, `items`,
  `dropped_claims`, `review_call`, `settled_usd`, `candidate_sha256`, `old_candidate_sha256` and
  `new_candidate_sha256`.
- **New trace-only reasons:** `plan_evidence_orphan` (20 characters), `plan_evidence_missing`
  (21), `keyword_over_cap` (16), `field_limit_trim` (16) and `harness_note_budget` (19).
- **New code values:** the `recheck` values `none`, `overturned`, `confirmed` and `failed`, and the
  call names `wN_bK`, `final_bK`, `relabel_bK` and `recheckN`.

Every code value fits the host's code form of at most 30 characters
(`[A-Za-z][A-Za-z0-9_]{0,29}`); no name has a dot.

### AC-38 · Optional items are dropped one by one, blocking items still block, and every drop is logged

- **Verified by:** At the validator entry point and through `harness_enrich.run`, with a stub
  generation carrier, a stub reviewer and a stub re-check that confirms every refusal, and with no
  model call:
  - (a) The gate's kept proposals of marat's attempts 2 and 3 and of sozvon's attempt 2, on their
    invented sources (taken from the gate's corpus by digest) and the runs' plans.
  - (b) Fictional short and five-window sources: a proposal with a `title` that is not in its
    evidence, a topic title with `<!--`, an outcome `actor` not in its evidence, outcomes under
    `article`, and a summary point in another language than the source.
  - (c) A review that refuses `t2.description`, `t3.keywords.2`, `o1.actor`, `outcomes.plan`
    (outcomes under `document`) and `b3.statement`; then one that refuses every optional claim.
    Then, on a five-window source:
    - a review that refuses every outcome row under `document` and accepts `outcomes.plan`;
    - a review that refuses a keyword that is its topic's only claim citing one fragment.
  - (d) A review that refuses `summary` (with a ref) and two optional items at attempt 1, then
    accepts `summary` at attempt 2 and refuses one optional item again (the stub repair narrows
    one dropped item and deletes the other). The same with `summary` refused at all three
    attempts. Then a proposal whose `b4` is format-dropped and whose
    review refuses `summary` and the candidate's `b5.statement` (the proposal's `b6`).
  - (e) A summary over 800 characters, an invalid `fragment_starts`, and a proposal without
    `doc_type`.
  - (f) `doc_type` as the only refused blocking item, with another class listed and one optional
    item refused.
- **Passes when:**
  - (a) Marat's candidates build without at least the units `b4`, `t2` (with its keywords), `o2` and
    `o5`, whose evidence holds the invented object form: 34 of 46 claims reviewed if no other item
    fails, and any other dropped unit is listed. Sozvon's keeps `o2` without its `due`. Each drop
    is logged with its field, item, reason (`harness_evidence_shape`, `harness_literal`),
    `decided_by` `format`, `window` 0 and `claims`.
  - (b) Each item is dropped by part 1's table, and the outcomes under `article` are dropped as a
    group. Later rows renumber, and Contents equals the remaining topics.
  - (c) The published note holds every other claim with the value and resolved evidence ranges the
    review accepted. `t2` is dropped with its keywords, only `t3`'s second keyword is gone, and
    `o1` keeps its kind and statement. After `outcomes.plan`, every outcome row and
    `plan_evidence` are gone. With every optional claim refused, the note holds `doc_type` and
    `summary` only. With every outcome row refused, `plan_evidence` is dropped as
    `plan_evidence_orphan`. With the keyword dropped, its topic's anchors no longer hold the
    fragment only that keyword cited. Each case is published at attempt 1, with no repair, and no
    `harness_anchor_support` or `harness_support_coverage` is logged.
  - (d) Attempt 2 runs. Its findings JSON carries the summary finding with `blocking` true and the
    two optional ones with `blocking` false and `dropped` true, and its prompt holds part 1's repair
    sentence. Attempt 2 publishes with one item dropped. In the second case nothing is published
    after three attempts, and the last reason is the summary's. In the third case the repair's
    `previous` marks the proposal's `b4` `dropped` and its `b6` refused, keeps `b5` accepted, and
    the findings JSON and the log lines name `b4` and `b6`, never the candidate's `b5`.
  - (e) Each is refused as now, and nothing is dropped.
  - (f) The relabel runs, and the relabeled candidate's refused optional item is dropped.
  - For every drop there is one `HARNESS_ITEM_DROPPED` line. The `items` and `dropped_claims` of
    `HARNESS_DROPS_APPLIED` equal the sums of those lines, and its two digests name the reviewed and
    the published candidate. Every published note has one `HARNESS_NOTE_LOSS`, whose
    `earlier_dropped` counts, in (d)'s first case, the attempt-1 item the repair deleted.
    `HARNESS_SOURCE_ACCEPTED` names the published digest. Every published
    note reads back through the note reader with its source bytes. Each attempt with a drop keeps
    `drops.json` and `candidate.published.md`.
- **Trace:** `HARNESS_ITEM_DROPPED`, `HARNESS_DROPS_APPLIED`, `HARNESS_NOTE_LOSS`,
  `HARNESS_SOURCE_ACCEPTED`, `HARNESS_ATTEMPT_REJECTED`.

### AC-39 · The claim budget, the keyword cap and an actionable field limit

- **Verified by:**
  - Render the text route's first-attempt and repair prompts, short and long.
  - Resolve and build stand C's kept proposals of attempts 1 and 2 on `en47k.md`'s plan of the run.
  - Fictional proposals: one with 130 summary points; one of 40 claims with 6 keywords on a topic.
- **Passes when:**
  - The prompts hold the budget sentence (8 topics short, 12 long) and the new topics sentence, and
    not amendment 5's topics sentence.
  - Stand C: 20 keywords are dropped `keyword_over_cap` and 48 `field_limit_trim`, which leaves 104
    claims. The candidate builds, or is refused only by an evidence code, which is listed.
  - The 130-point proposal is refused `harness_review_field_limit` with field `summary_points`, and
    `claims` and `limit` 120 in the finding, never with field `harness_error`. The next repair
    prompt holds that code's line.
  - The 40-claim proposal keeps all 6 keywords of its topic: under 120 claims nothing is trimmed.
- **Trace:** `HARNESS_ITEM_DROPPED`, `HARNESS_ATTEMPT_REJECTED`, `HARNESS_FINDING_ORIGIN`.

### AC-40 · The attempt limit and the note ceiling

- **Verified by:**
  - Replay through the broker's `Budget`, at USD 0.06 and at 0.10, the request reservations and
    settled costs of this gate's stand B attempt 1 and stand C attempt 3, in their order from
    `HARNESS_MODEL_REQUEST` and `HARNESS_MODEL_OUTCOME`.
  - Through `harness_enrich.run`, with stub carriers whose outcomes report costs:
    - (a) two attempts of USD 0.07 each, then a refusal that asks for a third;
    - (b) review calls that bring the epoch to USD 0.19;
    - (c) an ordinary run.
- **Passes when:**
  - At USD 0.06 each replay is refused at the request the run was refused at; at 0.10 neither is.
  - (a) The third attempt's limit would be 0.20 − 0.14 − 0.025 = 0.035, under 0.05. It is not
    started, and the epoch ends `model_budget` with detail `harness_note_budget` after two
    generation attempts.
  - (b) The next review call is not made, and the epoch ends the same way.
  - (c) Every attempt's broker budget and pilot reservation equal its `attempt_limit_usd`.
  - No epoch's settled spend passes USD 0.20.
- **Trace:** `HARNESS_ATTEMPT_STARTED` (`attempt_limit_usd`, `settled_usd`), `HARNESS_MODEL_REFUSED`.

### AC-41 · The plan evidence never costs an attempt by itself

- **Verified by:**
  - Render the first-attempt and repair prompts.
  - Resolve and build the gate's kept proposals of qadam's attempts 1 to 3, of stand A's attempt 1
    (on `en47k.md`'s plan) and of sozvon's attempt 1, on their sources.
  - Fictional cases: outcomes under `document` with no `plan_evidence`; the same with `[]`, and
    with a quote absent from the source; valid plan evidence with the review refusing
    `outcomes.plan`; `plan_evidence` under `correspondence`.
- **Passes when:**
  - `OUTCOME_RULE` still occurs verbatim once in each rendered text (AC-27), and part 4's sentence
    occurs once in the first-attempt and repair prompts.
  - Each kept proposal builds with `plan_evidence` dropped as `plan_evidence_orphan` and no
    finding on `outcomes.plan`.
  - The fictional cases drop every outcome row and the key, with `plan_evidence_missing` or the
    evidence code, one line per row; the refused `outcomes.plan` drops every outcome row; the
    orphan under `correspondence` is dropped.
  - No `harness_support_coverage` is logged on `outcomes.plan` or with `field=harness_error`.
- **Trace:** `HARNESS_ITEM_DROPPED`, `HARNESS_FORMAT_ACCEPTED`.

### AC-42 · A review call carries at most 30 claims

- **Verified by:**
  - Render the window, final and single-review prompts of these candidates, each rebuilt from its
    kept proposal with its run's plan: stand A's attempt-2 candidate (48 claims), stand B's
    attempt-2 candidate (41), and marat's attempt-1 candidate (46, short). Under 120 claims part 2
    trims no keyword, so they keep these sizes.
  - Render the same for a fictional candidate of 30 claims.
  - Through `run`, with a stub reviewer: a batch reply that leaves out two claims, then a full one.
- **Passes when:**
  - Stand A's windows have batches of 26 and 22 claims, stand B's of 27 and 14, and marat's two.
    Rows are whole, `doc_type` and `summary` are in batch 1, and `acceptable_types` is asked only
    there.
  - The batches of one window have the same prompt up to the claims.
  - The 30-claim candidate's prompts and call names equal amendment 5's.
  - The short reply is re-asked with "Missing claim IDs" naming the two IDs of that batch only, and
    the review then completes.
  - `HARNESS_REVIEW_WINDOW_RESULT` is logged once per window, with `batches` 2.
- **Trace:** `HARNESS_REVIEW_WINDOW_RESULT`, `HARNESS_REVIEW_REASKED`, `HARNESS_REVIEW_DECIDED`.

### AC-43 · Refusals cite text, and a refusal that rests on one reading is re-checked

- **Verified by:** At the validator entry point and through `run`, with stub re-check replies
  written for the test, on these cases:
  - n2-latin's kept attempt-3 reply on its rebuilt candidate;
  - grok-homelab's three kept replies;
  - marat's kept attempt-1 reply;
  - the seeded run's kept attempt-2 window results and final reply on its rebuilt candidate;
  - fictional cases:
    - a fragment claim refused `wrong_date` by one window, re-checked supported once with refs only
      before the contradicting ref and once with a ref after it;
    - a fragment claim contradicted by two windows;
    - `summary` refused with `refs: []`, and again with a ref;
    - `doc_type` refused with `refs: []` and another class listed with refs;
    - on stand A's rebuilt `en47k.md` candidate, `summary` refused with `refs: []` by the final
      call and `outcomes.plan` (in a fictional variant with outcomes under `note`) refused by it
      with refs;
    - a re-check call with two protocol faults.

  Render the generation, single-review, window and final prompts.
- **Passes when:**
  - **n2-latin.** All 7 refusals are re-checked, and no finding is made before the re-check. With
    the stub supporting `b3.statement` and `t3.description` and confirming the rest with refs:
    - the two supported claims are accepted (`overturned`);
    - the other optional refusals are dropped;
    - `summary` goes to the repair with the re-check's refs as its `reviewer` excerpts.
  - **grok.** Reply 1 is no protocol fault: `o2.actor` is refused `harness_review_literal` by
    `review`, no re-ask is made, and the claim is re-checked.
  - **marat.** The 8 refusals are re-checked. With a stub that confirms them, attempt 1 is
    published without their units, and no repair runs.
  - **seeded.** The 10 `no_support` refusals go into one re-check call, whose passages hold each
    claim's anchored fragments in at most 24,000 characters.
  - **Fictional cases.**
    - The `wrong_date` claim stays refused with refs only before the contradiction, and is
      overturned with the later ref.
    - The two-window claim is not re-checked.
    - `summary` with `[]` is re-checked; with a ref it goes to the repair un-re-checked.
    - `doc_type` is not re-checked; F5's relabel runs as AC-9 has it.
    - On `en47k.md`, `summary` and `outcomes.plan` each take a re-check call of their own. Each
      call's passages are at most 24,000 characters and hold, by part 6's priority, the lines the
      verdicts cited and then the claim's evidence ranges; the call is made, and no claim is left
      un-re-checked for its size.
    - The faulty re-check leaves its claims refused (`failed`), makes no third try, and the epoch
      goes on.
  - **Prompts.** Neither the single review nor the final prompt holds "For rejected claims refs may
    be empty.", and both hold the new sentence. `CHECKS` holds the name sentence once in each review
    prompt, and the generation prompt holds its names sentence. `REASONS` and the class contract's
    digest are unchanged.
  - **Log.** Each `HARNESS_RECHECK`'s `overturned` and `confirmed` add up to its `claims`, and every
    refusal has a `HARNESS_FINDING_ORIGIN` with `cited` and `recheck`.
- **Trace:** `HARNESS_RECHECK`, `HARNESS_FINDING_ORIGIN`, `HARNESS_REVIEW_DECIDED`,
  `HARNESS_LITERAL_REFUSED`.

### AC-44 · Every code that reaches a repair is explained

- **Verified by:** Render repair prompts (text short, text long, structured) whose findings hold
  each code that the two routes can send to a generation: the validator's codes raised with a
  field, `REASONS`, the host's findings and the runtime codes. A test collects the list from the
  source, as the host vocabulary test does.
- **Passes when:**
  - Every listed code has its line exactly once in a prompt whose findings hold it, and no line for
    a code the findings do not hold.
  - The lines for `harness_evidence_shape`, `harness_support_coverage` and
    `harness_review_field_limit` say what to write instead.
  - No `HARNESS_REASON_UNEXPLAINED` is logged in the runs of AC-38 to AC-43.
- **Trace:** `HARNESS_REASON_UNEXPLAINED` (none expected).

### AC-45 · The gate publishes 14 of 15, `en47k.md` 2 of 3 added runs, with every drop listed, under USD 1.00

- **Verified by:**
  - **Before the build.** Run `uv run --locked pytest` before and after the build.
  - **Replays.** The model-free replays of AC-38 to AC-44 on this gate's kept diagnostics, copied
    into the module's test fixtures (invented data only).
  - **The live run.** One live run after the build: the gate's 15 invented files once each
    (decision 359; the gate's own `en47k.md` run counts for the gate), and three more `en47k.md`
    runs, each alone on its own stand. These count for the `en47k.md` item.
    - Every stand has the configured limits.
    - A stand's pilot cap is at least its files' expected spend plus USD 0.20 for each file it runs
      at once (a note's whole ceiling, part 3), and within the worker's 0.95; a stand that runs one
      `en47k.md` file has a cap of at least USD 0.26.
    - A guard over the receipts stops the run when the total reaches USD 0.95.
    - Record the estimate before the first paid call, beside the task's running total of receipts
      read from its earlier sandbox reports, so that the owner's USD 3 a task stays visible. If the
      running total plus 0.95 would pass USD 3, the guard is lowered to fit.
  - **The reading.** An independent verifier, not the build's session, reads three things, with
    the attempts' diagnostics: every published note claim by claim against its source, every
    dropped item, and every overturned refusal.
- **Estimate**, from this gate's receipts:
  - **Short files.** Generation averaged USD 0.0053 an attempt (USD 0.127 over 24 attempts of the
    14 short files). A single review call costs about 0.0007–0.0013, and a re-check call is
    estimated at 0.002–0.004.
    - About USD 0.009 an attempt, and about 1.3 attempts a file with drops: about 0.012 a file and
      0.17 for 14.
    - At most about 0.068 a file: three attempts of 0.010 generation, two batch calls, two
      re-checks and three re-asks.
  - **`en47k.md`.** A first attempt's generation is USD 0.010–0.029. Two batches over five windows
    and a final pair are 12 calls (up to 18 with three batches), about 0.015–0.022, and one or two
    re-checks about 0.005.
    - About 0.045 when it publishes at attempt 1, 0.075 at attempt 2 and 0.105 after three.
    - At 0.6, 0.25 and 0.15 for these, about 0.06 a run and 0.24 for its four runs. At most 0.20 a
      run by part 3.
  - **Total.** About USD 0.41 expected. If every file and run reached its maximum together, it
    would be about 1.75, but the guard holds the total at 0.95. All of this is within the owner's
    USD 3 a task and 10 a day.
  - **Publication**, a judgement and not a measurement:
    - Part 4 removes the qadam and stand A refusals and sozvon's first.
    - Part 1 publishes marat at attempt 1, and part 6 keeps grok's actor out of the protocol.
    - Part 2 removes stand C's, and part 3 stand B's and stand C's budget stops.
    - Part 5 makes stand A's coverage fault less likely.
    - Sozvon and n2-latin still depend on a refused `summary` being repaired.

    So 13 to 15 of the 15 gate files, and `en47k.md` publishing at a chance of 0.7 to 0.85 a run:
    2 of 3 with a probability of 0.78 to 0.94.
  - **Time.** Batches and re-checks add about 60–150 seconds to an `en47k.md` attempt.
  - **A risk not weighed above.** Batches raise an `en47k.md` attempt's review calls from 6 to 12–18,
    while the epoch keeps amendment 5's three third tries. A fourth needed third try ends the epoch
    `review_protocol`. Re-check calls take no third try and do not count. AC-45 lists every third
    try per run, and a run lost this way is named.
- **Passes when:**
  - **The gate.** At least 14 of the 15 gate files are published by the Harness. The report states
    the count out of 15, and any corpus figure out of 43 eligible files and out of 45.
  - **`en47k.md`.** It is published in at least 2 of the 3 added runs.
    - Each `en47k.md` run's settled spend is at most USD 0.20.
    - No attempt passes its `attempt_limit_usd`, and no run makes more than three generation
      attempts.
    - No `harness_review_field_limit` is logged with `field=harness_error`.
    - Every `harness_attempt_budget` stop is listed with the attempt's `attempt_limit_usd`, its
      settled spend, the reservations in flight and the refused reservation. A stop whose settled
      spend, reservations in flight and refused reservation together are within the attempt's
      limit fails this criterion.
    - Every published `en47k.md` note has every required start among its fragment starts, no
      fragment longer than one reading window, and every row's anchors the fragments that hold its
      kept claims' evidence after the drops (part 1's rebuild rule). Per note are listed its
      fragment count, its topics with their anchors and, per row, its number of anchors. The
      independent verifier confirms for every summary point and topic that its anchored fragments
      hold its passage (AC-37's item).
  - **Drops.** For every file, every `HARNESS_ITEM_DROPPED` is listed (attempt, field, item,
    reason, `decided_by`, `window`, `recheck`, claims), with the published note's totals (`items`,
    `dropped_claims`, claims kept, `windows_emptied`) and its `HARNESS_NOTE_LOSS`: the earlier
    attempts' drops that a repair deleted (`earlier_dropped`) and the accepted claims a repair
    deleted (`repair_deleted`), each listed by field ID from the repair diffs.
    - The verifier judges every dropped item of every published note as true, partly true or false
      against the source. The counts are reported per file and are not a threshold.
    - Every published note whose drops emptied a reading window, or left only `doc_type` and
      `summary`, is named.
  - **Overturned refusals.** The verifier reads every overturned refusal. An overturned claim that
    the source contradicts fails this criterion: a wrong date, person, figure, kind or status, a
    flipped negation, or an earlier state stated as current.
  - **Published notes.** No published note holds a claim the source contradicts in those ways.
    Claims supported only in part are listed by field ID.
  - **Reviews.**
    - Re-checks are listed per file: calls, claims, overturned, confirmed and failed.
    - Refusals that cite no ref are counted by `decided_by`.
    - Every review call holds at most 31 claims.
    - Every protocol fault is listed with its call, batch, reasons and tries, and every third try
      with its run.
    - Every `HARNESS_SUMMARY_DETAIL` is listed with its attempt, `kinds` and `sent` (AC-37's item).
    - The chat `chat__C__telegram__marat.md` is published with class `correspondence` (AC-37's
      item).
  - **Repairs.** In every repair after a reviewed attempt, `kept` is at least 90% of
    `previous_accepted` less `item_refused` and `class_changed`. Every `unexplained` field is listed
    with its next verdict (part 8).
  - **Spend.** The total reported spend is at most USD 0.95. It is listed per file, with the
    attempts, their limits and the highest reservation.
  - **Host and diagnostics.** No `HARNESS_` block of the module log is missing from the host log,
    and no `RELAY_DROPPED` line drops one. Every attempt has a diagnostics folder with files.
  - **Tests.** No test that passed before the build fails after it.
- **Trace:** Per run: the result and class, attempts with their limits and findings (reason,
  `decided_by`, `window`), drops, re-checks, batches, re-asks and tries, `HARNESS_REPAIR_DIFF`, and
  spend with cached input tokens.

### Replaced wording of amendment 6

Each earlier passage below is replaced by the text after it. Passages that record what was checked
before a build are records and stay.

- "Format check, source review and repair":

  > Publish only when the terminal, format and source-review checks all pass on the same candidate
  > in the current epoch. A rejection sends bounded findings with field IDs and reason codes. A
  > claim may be narrowed or an optional unsupported claim removed by the next attempt.

  Now: "Publish only when the terminal and format checks pass and the source review accepts every
  blocking field, on the same reviewed candidate in the current epoch; an optional item that is
  malformed or refused is dropped and the rest is published (amendment 6, part 1). A rejection of
  a blocking field sends bounded findings with field IDs and reason codes, the dropped optional
  items included, and the next attempt may narrow a claim or remove an optional one."

  > The entire published note is bound to the verdict by its digest.

  Now: "The entire published note is bound by its digest to the verdict of the reviewed candidate it
  reduces (amendment 6, part 1)."
- AC-3, "Passes when":

  > An ineligible outcome is refused,

  Now: "An ineligible outcome is dropped and never published (amendment 6, part 1),".

  > No failed candidate is published.

  Now: "No refused claim is published."
- Amendment 2, part C:

  > The host never removes the field.

  Now: "The host never removes a blocking field; a refused optional literal is dropped (amendment 6,
  part 1)."

  > In a review, `harness_review_literal` is a reviewer-protocol error and follows part B
  > (re-asked once; a second one ends the epoch `review_protocol`).

  Now: "In a review, `harness_review_literal` refuses the claim, decided by its call, and goes to
  amendment 6's re-check; it is not a protocol error."
- Amendment 4, part 4, "The coverage refusal names its key":

  > It is a finding of that field with `decided_by`
  > `format`, logged with that `field`, and the next repair's `previous` marks `outcomes.plan`
  > refused at `/plan_evidence`.

  Now: "An orphan `plan_evidence` and outcomes whose plan has no support are dropped (amendment 6,
  part 4); any other mismatch is a blocking finding of that field with `decided_by` `format`,
  logged with that `field`."
- AC-24, "Verified by":

  > attempt 1 writes a 40-claim proposal and the review
  > refuses 4 claims, one of them a topic description;

  Now: "attempt 1 writes a 40-claim proposal and the review refuses 4 claims: `summary` and three
  optional claims, one of them a topic description;".

  > - attempt 1 is refused at the format check on an outcome's `actor` (`harness_literal`), and the
  >   stub deletes the actor;

  Now: "attempt 1 is refused at the format check on a summary over 800 characters
  (`harness_summary_length`), and the stub shortens it;". In "Passes when", "1 refused and the
  rest unreviewed in the second" refers to `summary`.
- AC-27, "Passes when":

  > Each case is refused `harness_support_coverage` with field `outcomes.plan` and `decided_by`
  > `format`; `HARNESS_ATTEMPT_REJECTED` carries `field=outcomes.plan`; the next repair's
  > `previous` marks `outcomes.plan` refused at `/plan_evidence`.

  Now: "The first case drops every outcome row with `plan_evidence_missing`; the second and third
  drop `plan_evidence` with `plan_evidence_orphan`; no case is refused (amendment 6, part 4)."
- AC-31, "Passes when":

  > and `unexplained` is at most 1.

  Now: "and every `unexplained` field is listed with its next verdict (amendment 6, part 8)." The
  same holds for AC-37's reference to AC-31's rule.
- AC-35, "Verified by", (ii) and (iii):

  > (ii) attempt 1's summary has a year and the review refuses one summary point, and attempt 2's
  > stub removes the year and narrows the point in `PREVIOUS.json`; (iii) as (ii) with a review
  > that also refuses `summary`;

  Now: "(ii) attempt 1's summary has a year and the review refuses one summary point, which the
  stub re-check confirms; (iii) attempt 1's summary has a year and the review refuses `summary`
  with a ref, and attempt 2's stub removes the year in `PREVIOUS.json`;". In "Passes when", (ii)
  now reads: "attempt 1 is published with the point dropped and the summary as written, `sent` 0";
  (iii) now reads: "the review's `summary` finding carries `kinds`, `sent` is 1, the repair prompt
  holds the sentence of part 3, and attempt 2 is published".
- Amendment 5, part 2, "Contents": the topics sentence is replaced by amendment 6, part 2's.
- Amendment 5, part 1, "After the last try": it gains "A re-check call (amendment 6, part 6) is
  the exception: after its last try its claims stay refused and the epoch goes on."
- AC-37: its live run is superseded by AC-45, which carries its per-part anchor item, its
  `HARNESS_SUMMARY_DETAIL` listing and the chat's class. AC-37 is met when AC-45 passes; its
  model-free items stand as written.
- The budgets of earlier criteria. F1's USD 0.06 attempt ceiling, wherever an earlier part or
  criterion names it, reads as the attempt's `attempt_limit_usd` (part 3), and a run's USD 0.10 as
  the note's USD 0.20. In particular:
  - AC-12, "Passes when":

    > and each run's settled spend is at most USD 0.10

    Now: "and each run's settled spend is at most USD 0.20 (amendment 6, part 3)".

    > settled spend above
    > USD 0.06 less that request's reservation, that is a permanent refusal

    Now: "settled spend, with the reservations in flight, above the attempt's `attempt_limit_usd`
    less that request's reservation, that is a permanent refusal".
  - AC-23 and AC-31, "Passes when": "Each run's settled spend is at most USD 0.10" reads "at most
    USD 0.20 (amendment 6, part 3)".
  - A stand's pilot cap of "at least USD 0.06 times the files it runs at once" (AC-31, AC-37) reads
    "at least USD 0.20 times the files it runs at once".

  The existing tests that build `Budget(0.06, …)` test the class with a value of their own and keep
  working.
- The single review and final prompts' sentence "For rejected claims refs may be empty." (code
  text, quoted in no earlier part) is replaced as part 6 says.

### Scope of amendment 6

- **May change:**
  - `harness_validation.py`:
    - item-level checks and their drops, the plan evidence rule, the keyword cap and trim, and the
      field limit's finding;
    - review batches in the single-review, window and final prompts and checks;
    - the re-check prompt and its check, and the literal refusal as content;
    - the refs sentence of the single and final prompts, and `CHECKS`' name sentence.
  - `harness_enrich.py`:
    - drops and the reduced candidate, the blocking rule of publication and repair, `blocking` and
      `dropped` in findings, and `dropped` in `previous`;
    - the re-check calls, batches in `review_candidate` and `ask`, and F5's blocking-only
      condition;
    - the note ceiling, and the budget, topics, names and plan sentences of the task;
    - the code table and its lines, the new log blocks and keys, and the new diagnostics files.
  - `harness_broker.py`: `GENERATION_LIMIT` 0.10, and an attempt limit passed per attempt.
  - `harness_worker.py`: passing the attempt's limit to the broker and the pilot reservation.
  - `harness_structured.py`: only shared finding and prompt code (the code lines in its repair).
  - The tests and fictional fixtures of the above:
    - a new `tests/test_harness_amendment6.py`;
    - the earlier Harness tests only where AC-24, AC-27, AC-31 and AC-35 are replaced above;
    - copies of this gate's kept diagnostics and of the corpus files the replays need (invented
      data only).
  - `tests/fixtures/host_vocabulary.json`, and `tests/test_host_vocabulary.py` only if needed: the
    keys and codes of part 9. The server's `PipelineProcess.ts` key sets and their tests, under
    that repository's own rules. Both files hold other sessions' uncommitted changes; the build adds
    its entries and keeps everything else.
- **Must not change:**
  - `door.py`, `door_steps.py`, the other `door_*` modules, `converters/` (the `docling_*` files
    included), `model_config.py` and `harness_note_reader.py`. The design needs none of them: the
    note ceiling lives in `run`, and the describe deadline, the diagnostics folder and the layer are
    passed as now.
  - The note format version, the Contents format and the anchor spelling.
  - The class contract and its digest, `REASONS`, the reading windows and the required starts.
  - The validator's outcome content rule and `OUTCOME_RULE`'s text.
  - Decision 358's rules for `doc_type` and `summary` (rules 1 and 2 and the silent reasons), and
    F6 for fragment claims.
  - At most three generation attempts per epoch, and a reviewer fault never spends one.
  - `REVIEW_LIMIT`, the 80 requests, `max_price`, `listed_prices`, the reservation formula, the 384
    KiB request limit, the 420-second attempt, the lead's 16,384 and the review's 6,000 tokens.
  - `MAX_FIELDS` (120), the epoch's three third tries, and amendment 5's `summary_names_detail`
    rule.
  - Logs without content on every layer, and diagnostics on the synthetic layer only.
- **Keeps working:** AC-1 to AC-37 as written and as replaced above. Where a criterion's stub
  reviewer refuses an optional item, a stub re-check that confirms it is added.

### Open questions of amendment 6

- 2026-12-07 · [owner, not blocking this build; the open content question, option 2] Part 6
  re-checks a fragment claim's `no_support` refusal rather than reading it as silent. If the owner
  makes "no support" silent for fragment claims, that re-check is no longer needed.
- 2026-12-07 · [owner, not blocking this build; options 1, 3 and 4] `outcomes.plan` stays a fragment
  claim whose refusal drops the outcomes. The topics budget assumes Contents stays the topics. A
  composite record still carries no outcomes, so `en47k.md`'s action registers stay out of its
  notes. Each follows today's rule.
- 2026-12-07 · [non-blocking] A re-check overturns a refusal by one window's contradiction only with
  a ref at or after it (F6). A false `wrong_date` whose cited lines lie after the claim's support,
  as in the seeded run's `b11`, therefore still drops the claim. AC-45 lists such cases.
- 2026-12-07 · [non-blocking] The batch of 30 claims, the re-check's 12 claims and 24,000
  characters, and the prompt's budget (80 claims, 24 points, 8 or 12 topics, 3 keywords) are chosen
  from one gate. AC-45 lists the faults per batch and the claims per candidate.
- 2026-12-07 · [non-blocking] USD 0.10 an attempt and 0.20 a note are the fictional trial profile's.
  An instance for real data decides its own when it is enabled.
- 2026-12-07 · [non-blocking] The live run reads "the gate plus `en47k.md` three runs" as four
  `en47k.md` runs in all: the gate's own run counts for the gate, and the three added runs for the
  2-of-3 item.

## Amendment 7 2026-12-07 · The re-check's overturn rule and its log, tolerated keyword and evidence forms, a line for every code, the acceptance chain of a reduced note

This amendment changes the built amendment 6 after its live gate (AC-45), run on 2026-12-07 (the
product session's `t326-gate-a6-2026-12-07` folder: `REPORT.md`, the read-only figure check
`VERIFY-figures.md`, the independent reading `INDEPENDENT-READING.md`, `drops-source-read.txt`,
`overturned-read.txt`, the stands' logs and the diagnostics kept under
`stand-*/diagnostics-kept/harness/`, all on invented data). The gate passed: 15 of 15 files were
published, `en47k.md` in 4 of 4 runs, for USD 0.363981. The reading found the published notes true
or nearly so, but it counted 16 dropped items of which 12 were true, and it found two defects of
mechanism rather than of the model.

It follows decisions 357, 358 and 360. It leaves the owner's open product request 328 as it is, and the
three content rules the reading proposes are put to the owner below, not decided. The specification
carries one status, so it is `draft` again until one Verifier reads this section; nothing of it is
built before that reading. Earlier parts are not edited: the passages it supersedes are quoted under
"Replaced wording of amendment 7", and where this section and an earlier one differ, this section
holds.

### What was checked in the code and the gate's logs

- **Re-checks.** Five calls re-checked 22 claims: 14 were overturned, 5 stayed dropped although the
  re-check answered `supported`, and 3 stayed dropped because the re-check refused them (one
  chat's `o6.statement`, `o7.kind` and `o7.statement`, all false per the reading).
- **The 5 held refusals.** All five were decided by one window's contradiction, and all five fail
  only the last condition of `overturns()` (`harness_enrich.py` line 890): "some ref at or after
  the last contradicting ref".
  - Stand B, `b26.statement`: window 4 supported it (bytes 36,093–37,059, the ledger lines in f25,
    its only anchor), and window 5 alone refused it `insufficient_evidence`, citing another
    fragment (bytes 41,220–42,244, last start 41,927). The re-check cited L164–L169 and L171,
    from byte 36,093, all inside f25.
  - Stand D, `t1.title` and `t1.keywords.1` to `.3`, the chapter-1 topic: window 1 supported each,
    and window 2 refused each `document_class`, citing chapter 2's opening lines (last starts
    18,690 and 18,457). The re-check cited text from byte 112 to 10,822, and each claim had a ref in
    the topic's anchors f2, f3 and f6 (the title's own refs lay in f2, f3 and f5). The topic fell,
    and D's Contents skips chapter 1.

  Both are logged `recheck=confirmed`, the label of a refusal the re-check itself upheld. The
  reading judges all five true and names no later passage that revises them.
- **The 14 overturns.** Ten came from the three short files' single reviews (`decided_by`
  `review`), where the position condition does not apply. Of stand B's and D's four, `b2` and `b4`
  had neither window support nor a contradiction (`no_support`). `t1.description` was decided by
  window 2 and cited a ref at or after 18,690. `b13` was decided `no_support` although window 3
  contradicted it `unsupported_clause`: `check_final` (`harness_validation.py` lines 1619–1642)
  records contradictions only for a claim decided `window`, so no window condition applied to it.
  Its ref starts at 27,466, the start of that contradiction. The reading found 8 supported, 5 partly supported and 1
  unsupported (a chat's `date`, the day a course starts rather than the chat's own date).
- **Why the position rule exists.** It is F6's rule for a window contradiction, which decision 358
  keeps for the window check of a fragment claim. Amendment 4 already limited it, for a
  document-level claim, to `later_revision`, because in a composite record source order is not time
  order. Amendment 6 copied it into the re-check unchanged. A re-check is given the claim's own
  anchored passages and the contradicting lines (amendment 6, part 6), so it reads both. A
  contradiction that asserts no contrary value (`insufficient_evidence`: this window holds nothing on
  the claim; `document_class` or `unrelated_keyword` given to a claim they do not fit) is not
  resolved by position, while one that states a contrary value (a date, an actor, a kind, a clause)
  may be a later change, which only a later ref can show resolved.
- **Format drops of true content.** The reading's nine format-caused true losses:
  - six topics (all five of `n2-latin`, the only one of `n3-akt`), 24 claims, all through
    `harness_claim` (`harness_validation.py` line 777) on keywords written
    `{"value": {"value": "…", "evidence": […]}}`. The agent wrote all 12 such keywords this way and
    every title and description well-formed. The prompt shows a keyword flat (`prompt.txt`, the
    `keywords` row) but its sentence says only "keywords a list of claim objects", next to summary
    points written `{"statement": {"value", "evidence"}}`. `resolve_text_proposal` already accepts
    the reverse shorthand for a summary point (line 790). The topic itself falls by part 1's table
    of amendment 6: "row `tN` when no keyword remains";
  - stand A's `b7.statement`, refused `harness_evidence_duplicate` (`build`, line 890): its evidence
    held the same quote as a bare string and again as a `{"chunk", "quote"}` object, two forms that
    resolve to one range. The repeat adds nothing and loses nothing;
  - one chat's `o2.actor` and `o3.actor`, refused `harness_literal`: each cited the plan sentence,
    which does not hold the name; the name stands only in the speaker label of the message. This is
    the literal rule working as written, not a form fault, and has another root.
- **An unexplained code.** Stand C's attempt 1 ended `harness_proposal_invalid` with field
  `runtime`. The worker had logged `HARNESS_PROPOSAL_INVALID` with `check=assembly_and_parts` (the
  agent wrote `assembly.json` and parts both), but the finding carries only the code, and
  `CODE_LINES` has no line for it, so attempt 2 logged `HARNESS_REASON_UNEXPLAINED`. Attempt 2
  published. A scan of the five `harness_*.py` modules finds more codes that can reach a generation
  without a line:
  - the worker's runtime codes that are not stops: `harness_progress_limit`,
    `harness_terminal_missing`, `harness_worker_failed`, `harness_proposal_invalid`,
    `harness_runtime_unavailable`, `harness_output_limit`, `harness_broker_unavailable`,
    `harness_view_attestation`, `harness_input_limit`, `harness_sandbox_setup`, and the five built
    from the broker's reason (`harness_model`, `harness_hosted_tool`, `harness_provider`,
    `harness_upstream`, `harness_upstream_stream`);
  - validation codes of the proposal, such as `harness_json`, `harness_utf8`, `harness_anchors`,
    `harness_evidence_anchor`, `harness_anchor_support` and `harness_mention_order`.

  AC-44's test checks only `REASONS` and a fixed list.
- **The acceptance runner.** The runner that the gate reused from the a5 gate requires a
  `HARNESS_FORMAT_ACCEPTED` whose `candidate_sha256` equals the committed note's. Under amendment 6
  a review that drops items commits the reduced candidate, so the 4 notes with review or window
  drops (stand B, stand D and two chats) were marked `unverified`: 13 of 15 by the runner, 15 of 15
  by the Harness. The figure check confirmed the chain by hand for all 18 notes: the format verdict's
  digest equals `HARNESS_DROPS_APPLIED`'s `old_candidate_sha256`, whose `new_candidate_sha256`
  equals `HARNESS_SOURCE_ACCEPTED`'s digest and the note's content ID. A relabel would also defeat
  the runner, since it logs a second `HARNESS_FORMAT_ACCEPTED` in the same attempt.

### 1 · A re-check overturns on support in the claim's anchors; only a contradiction that asserts no contrary value needs no later ref

- **How a re-check is read.** A refusal is **overturned** when all of these hold:
  - the re-check's final verdict is `supported`, and its refs resolve inside the passages
    (unchanged);
  - a literal's value occurs in one of those refs (unchanged);
  - at least one ref lies in the claim's own anchors (unchanged);
  - for a refusal with recorded contradictions, whatever decided it (`window`, `no_support` or
    `final`):
    - the passages held every contradicting ref: every line that overlaps a contradicting range is
      among the call's lines. A claim cut for size (amendment 6, part 6) may lose them, and then it
      is not overturned;
    - when a contradiction's reason states a contrary value, that is every reason of `REASONS`
      except `insufficient_evidence`, `document_class` and `unrelated_keyword`, some ref lies at or
      after the last such contradicting ref in source order (F6's rule). A contradiction with one of
      those three reasons asserts no contrary value and has no position condition;
  - for a refusal of an optional claim decided by `review` or `final` with reason `later_revision`
    or `unresolved_conflict` whose verdict cited refs, some ref lies at or after the last ref that
    verdict cited. Only optional claims reach this condition: `doc_type` is never re-checked, and
    `summary` is re-checked only when its verdict cites no ref (amendment 6, part 6).
- **The contradictions are recorded whatever decided the claim.** `check_final` records each
  contradicting window's ranges, with that window's reason, whenever a window contradicted the
  claim, and no longer only when the claim was decided `window`. A `no_support` refusal with a
  contradiction therefore meets the conditions above. Its re-check passages and its repair
  excerpts also hold the contradicting lines, by amendment 6's rules, as a window-decided refusal's
  already do.

- **Two contradicting windows are not re-checked, whatever decided the claim.** Amendment 6 does
  not re-check an optional item that two or more windows contradicted, but `recheck_wanted`
  (`harness_enrich.py` line 883) takes every `no_support` refusal without counting them. Now that a
  `no_support` refusal carries its contradictions, the code follows amendment 6: a refusal of an
  optional item decided `no_support`, `review` or `final` is re-checked only when at most one window
  contradicted it (its `conflict_windows`). In this gate every re-checked `no_support` refusal had
  at most one (`b2` and `b4` none, `b13` one), so no figure changes.

  Nothing else changes: the re-check's prompt, reply and limits, the faults, and the window check
  itself, which keeps F6 under decision 358.
- **What a held refusal is called.** The `recheck` value of a re-checked claim is one of:
  - `overturned`: the claim is accepted;
  - `confirmed`: the re-check itself answered `unsupported` or `insufficient`;
  - `held_literal`, `held_anchor`, `held_unshown` or `held_order`: the re-check answered
    `supported`, and the host held the refusal for the first failed condition, in this order: the
    literal's value in no ref; no ref in the claim's anchors (or no ref at all); a contradicting
    ref not shown; no ref at or after a conflict of order;
  - `failed`: the call failed (unchanged).

  A held refusal is treated as a confirmed one: an optional item is dropped and a blocking one goes
  to the repair. A held blocking refusal cannot arise from today's rules: `doc_type` is never
  re-checked; `summary` is re-checked only when its verdict cites no ref, is anchored to the whole
  work and is no literal, and a `supported` re-check must cite refs (`check_recheck`,
  `harness_validation.py` line 1861); and a `summary` with a window contradiction and no final ref is
  decided `window` (`check_final`, line 1633), which is not re-checked. The rule below is a guard
  for a later change. A held blocking refusal keeps the refusing verdict's `reviewer` excerpts (the
  re-check's refs support the claim and would read as its fault), and its finding carries
  `"recheck": "<held value>"`. The repair prompt explains each held value once, as it explains a code
  (part 3):
  - `held_literal`: a second reading found support, but none of its cited text holds the value; cite
    a passage that holds it character for character;
  - `held_anchor`: a second reading found support only outside the fragments the claim cites; cite
    the supporting passage;
  - `held_unshown`: the contradicting text could not be given to a second reading; narrow the claim
    to what the source states without dispute;
  - `held_order`: a second reading cited support only before the text that contradicts the claim;
    state the later state, or that it changed.

  The value is logged in `HARNESS_ITEM_DROPPED` and `HARNESS_FINDING_ORIGIN`.
- **`HARNESS_RECHECK`** gains `kept`, the claims held this way. Its `overturned`, `confirmed` and
  `kept` add up to `claims`; a failed call still counts its claims `confirmed`, with the protocol
  code as its `reason`.
- **Against this gate.** Replayed by hand on the kept replies and window results (the passages'
  lines located in the source by their text):
  - the 14 overturns stay overturned. The ten of the short files have no order reason (their
    reasons are `wrong_actor`, `wrong_kind`, `unrelated_keyword`, `unsupported_clause`,
    `insufficient_evidence` and `wrong_scope`). Stand B's `b2` and stand D's `b4` have no
    contradiction. Stand D's `t1.description` (`document_class`) was shown its contradicting lines.
    `b13` (`no_support`, contradicted `unsupported_clause`) was shown its range and cites a ref at
    27,466, the start of that range;
  - the 5 held refusals become overturns: their reasons (`insufficient_evidence`, `document_class`)
    assert no contrary value, each re-check cited f25 or the topic's anchors, and each was shown
    every line of the contradicting ranges;
  - the 3 refusals the re-check upheld stay `confirmed`.

  So 19 of 22 are overturned. Stand B and stand D would have published with no drop, and D's
  Contents would cover chapter 1. The reading judges the five new overturns true. It judges
  `t1.description`, published with its topic, partly true (one word, "hired", where the equipment
  was bought).

Why. Options:

1. Drop the position condition from the re-check altogether. It also drops the only guard against a
   later passage that revises the claim.
2. Show the re-check the refusal and its reason, and ask it to rule on the contradiction. Amendment
   6 withheld the earlier verdict so that the second reading is fresh; showing it anchors the reader
   to the refusal.
3. Keep the position condition only for `later_revision` and `unresolved_conflict`. A later
   change is often labelled `wrong_date`, `wrong_actor`, `wrong_kind` or `unsupported_clause`
   (`CHECKS` asks for `unsupported_clause` on a flipped negation or quantity), and the gate measured
   the re-check as lenient on dates and actors, so such a refusal would fall to earlier text.
4. Drop the position condition only for the three reasons that assert no contrary value, keep it
   for every other, and require that the re-check was shown the contradicting text, whatever decided
   the claim: chosen. A claim still passes only on a `supported` verdict that cites resolving text
   inside its own anchors, after a reading that had the contradicting lines in front of it. The
   gate's evidence (`insufficient_evidence` on `b26`, `document_class` on D's topic) is covered, and
   decision 358's real contradictions (a wrong date, a wrong person, a later revision) keep their
   guard. Amendment 6's false `wrong_date` before its contradiction still drops, as amendment 6
   accepted.

### 2 · A keyword nested one level too deep, and a repeated evidence element, are read as written

- **Tolerated forms.** On the text route the host normalises the proposal once, right after it
  parses as the first-attempt shape and before `claim_paths`, the fingerprints, the format drops
  and every other check. `resolve_text_proposal` applies the same function, so a proposal that
  reaches it by the other path is read alike; a second application changes nothing.
  - **A nested keyword.** A keyword item that is exactly `{"value": X}`, where X is an object with
    exactly the keys `value` and `evidence`, becomes X. Nothing else is unwrapped: any other key, a
    deeper nesting or another position is refused as now.

  The normalised proposal is the one the host keeps as the draft, shows in `PREVIOUS.json`, and
  fingerprints; the agent's raw output is kept as `proposal.json` in the diagnostics, as now.
- **A repeated range.** On the text route, where the host resolves a claim's evidence
  (`resolve_text_proposal`'s binding, and the fingerprints of `proposal_prints`), an element whose
  resolved range equals that of an earlier element of the same claim is skipped, and the first is
  kept, whatever forms the two have (a bare quote, a `{"chunk", "quote"}` object, a byte pair or an
  `x` ID). This applies to every evidence array: a core field, a row's claim, a keyword and
  `plan_evidence`. The kept element cites the same bytes, so nothing is lost. `build`'s
  `harness_evidence_duplicate` stays as a guard, and the structured route keeps it as now.
- **Log.** `HARNESS_SHAPE_TOLERATED`, once per item, form and attempt, however often the format
  checks rerun, with `harness_attempt`, `field` (the claim's field ID in the proposal's numbering,
  such as `t2.keywords.1` or `b7.statement`) and `form`. The form is `keyword_nested`, written where
  the proposal is normalised, or `evidence_repeated`, written where the evidence is bound.
- **The prompt.** The task's sentence "topics rows contain title, description and keywords, with
  keywords a list of claim objects." becomes:

  > topics rows contain title, description and keywords, with keywords a list of claim objects,
  > each one written {"value": "<keyword>", "evidence": [...]} directly, never wrapped in another
  > key as a summary point's statement is.

  `example_proposal` does not change: it already shows a keyword flat.
- **What does not change.** A topic still needs at least one keyword: when every keyword of a topic
  is dropped for another fault, the topic is dropped, as amendment 6's table says. The literal rule
  does not change: the two chat actors that cited a sentence without the name stay a drop (an open
  question below).
- **Against this gate.** `n2-latin`'s 9 and `n3-akt`'s 3 keywords are unwrapped, and their six
  topics reach the review whole. Stand A's `b7` binds its bare quote, skips the `{"chunk", "quote"}`
  object that resolves to the same range, and reaches the review. Seven of the reading's twelve
  true losses would have reached the review.

Why. Options:

1. Unwrap the one exact nesting and skip a repeated range: chosen. Each form has one reading, the
   value and evidence are then checked as any other, and nothing the agent wrote is lost or
   invented; the host already reads a summary point's reverse shorthand the same way.
2. Drop only the malformed keyword and keep the topic. In both files every keyword was nested, so
   this would keep topics without keywords, a change of the published row shape that the header
   readers outside these modules read. It would also still lose every keyword.
3. Send a shape finding to a repair. Under decision 360 drops alone never cause a repair, and a
   repair costs an attempt.

### 3 · Every code that can reach a generation has a line, and the proposal file's check reaches the repair

- **The check reaches the finding.** When the worker has logged `HARNESS_PROPOSAL_INVALID` in the
  attempt, the runtime finding `harness_proposal_invalid` carries its `check`. The code's line
  names the check and adds its fix:
  - `assembly_missing`, `export_missing`: write `/work/scratch/assembly.json` (or its parts) before
    finishing;
  - `assembly_and_parts`: write either `assembly.json` or the parts `assembly.part1.json`, … , never
    both;
  - `parts_gap`, `parts_too_many`: number the parts from 1 without a gap, at most 8;
  - `parts_conflict`: put each core field, each support key and each other top-level key in one part
    only;
  - `parts_invalid`, `json_invalid`, `json_duplicate_key`, `json_constant`, `json_not_object`: each
    file is one JSON object, with each key once and no `NaN` or `Infinity`;
  - `assembly_empty`, `assembly_not_regular`, `assembly_too_large`, `size`: write one regular,
    non-empty file within the worker's limit, stated in KiB;
  - `base64`: the run failed outside your proposal; do the task as before;
  - `export_repeated`: export the proposal once;
  - `input_attestation`: do not change the input files.
- **The worker's other codes.** Each runtime code that is not a stop gets a line. Where the agent can
  act, the line says what to do:
  - `harness_progress_limit`, `harness_input_limit`: read less into the conversation and write
    `assembly.json` earlier;
  - `harness_output_limit`: write the proposal in parts;
  - `harness_terminal_missing`, `harness_worker_failed`: write `assembly.json` and finish the
    session normally;
  - `harness_view_attestation`: do not change the files under `/work/inputs`.

  Where it cannot (`harness_runtime_unavailable`, `harness_broker_unavailable`,
  `harness_sandbox_setup`, `harness_model`, `harness_hosted_tool`, `harness_provider`,
  `harness_upstream`, `harness_upstream_stream`), the line says: "the run failed outside your
  proposal; do the task as before."
- **The validation codes.** Each code the proposal's parsing, resolution, build or drops can raise
  gets a line in the style of amendment 6, part 7.
- **The held values.** The four `held_*` lines of part 1 are kept in the same table, and the
  enumeration counts them.
- **The enumeration.** A test collects every code literal of the five modules
  (`harness_validation.py`, `harness_structured.py`, `harness_enrich.py`, `harness_worker.py`,
  `harness_broker.py`): the code arguments of `ValidationError`, `require`, `RuntimeError`,
  `HarnessFailure` and `ReviewFault`, the worker's export checks, and the codes it builds from the
  broker's reasons. The worker holds those broker reasons as one constant that the test reads. Codes
  may hold digits. Every collected code must be either in `CODE_LINES` or in one exempt set that the
  test holds, each entry with its group. The groups:
  - the stops (`STOPS`) and the epoch's failure codes, which end an epoch;
  - the reviewer's protocol codes, which are re-asked and never become a generation finding;
  - the handoff, view and section-map codes raised by `prepare` before the first attempt;
  - names that the scan collects but that are field names, not codes.

  A new code therefore fails the test until it is given a line or a group.

Why. Amendment 6 gave lines to the codes its authors listed; the test checked the same list, so a code
outside it was found only by a live run. Collecting the codes from the source closes that.

### 4 · Acceptance binds a reduced note to its verdict through the drops chain

- **One more key.** `HARNESS_SOURCE_ACCEPTED` adds `old_candidate_sha256`: the reviewed candidate
  whose verdict the published note rests on. It equals `candidate_sha256` when the review dropped
  nothing.
- **The rule an acceptance runner applies.** A note counts as published by the Harness when all of
  these hold:
  1. the note's content ID equals `candidate_sha256` of exactly one `HARNESS_SOURCE_ACCEPTED` of its
     epoch, at attempt k;
  2. R, the reviewed candidate, is the last `HARNESS_FORMAT_ACCEPTED` of attempt k; when attempt k
     logs `HARNESS_CLASS_RELABELED`, R equals its `new_candidate_sha256`. A `HARNESS_REVIEW_STARTED`
     of attempt k names R. When `HARNESS_SOURCE_ACCEPTED` carries `old_candidate_sha256`, it equals
     R;
  3. if R equals the note's digest, no `HARNESS_DROPS_APPLIED` of attempt k names an
     `old_candidate_sha256` other than `-`;
  4. otherwise exactly one `HARNESS_DROPS_APPLIED` of attempt k has `old_candidate_sha256` R and
     `new_candidate_sha256` equal to the note's digest.

  A note that fails one of these is `unverified`, and the report names the condition it failed. The
  rule reads logs of amendment 6 as well, which have no `old_candidate_sha256` on the accepted line.
  The runner lives with the session that runs acceptance, not in this module; AC-50 uses a runner
  that applies this rule.

Why. Amendment 6 bound the published digest to its verdict through `HARNESS_DROPS_APPLIED`, but
named the chain only in prose. A runner written for amendment 5 counted 13 where 15 were published.
The rule is written here so that the next gate counts by it, and the key lets a reader see the chain
in the accepted line.

### 5 · Host vocabulary

No new key. `HARNESS_SHAPE_TOLERATED` is a new block whose keys `harness_attempt`, `field` and
`form` exist. `kept` (a counter) and `old_candidate_sha256` (a digest) are reused on new blocks.
The new code values are the `recheck` values `held_anchor`, `held_literal`, `held_unshown` and
`held_order`, and the `form` values `keyword_nested` and `evidence_repeated`, each within the code
form of 30 characters. The server's key sets therefore need no change. `host_vocabulary.json`
changes only if its test lists code values.

### AC-46 · A re-check overturns on support in the claim's anchors, and a held refusal is not called confirmed

- **Verified by:** Through `harness_enrich.run`, with stub carriers that replay the kept replies of
  this gate's diagnostics by call name (window, final and re-check replies), on the rebuilt
  candidates and the runs' plans, with no model call:
  - stand B's attempt 1 and stand D's attempt 1 (`en47k.md`);
  - the attempts of the two chats and the meeting that made a re-check (one chat's attempt 1, the
    other's attempt 2, the meeting's attempt 1).

  Fictional cases on a five-window source, each re-checked `supported`:
  - (i) a fragment claim refused by one window `wrong_date`, with refs inside its anchors only before
    the contradiction, then with one after it;
  - (ii) the same claim refused `insufficient_evidence`, with refs only before it;
  - (iii) a claim silent in every window but a later one that contradicts it `later_revision`
    (decided `no_support`), with refs only before the contradiction;
  - (iv) a claim whose contradicting lines are cut from the re-check's passages for size;
  - (v) a literal with a ref that lacks its value;
  - (vi) a claim with refs outside its anchors only;
  - (vii) on a short source, an optional summary point refused `later_revision` by the single
    review with refs, with re-check refs only before the refusing verdict's last ref;
  - (viii) a five-window source, an optional summary point that no window supported and two windows
    contradicted (decided `no_support`), with a stub re-check that would support it;
  - (ix) render a repair prompt from findings written for the test: a `summary` finding with each
    `held_*` value in turn and the refusing verdict's excerpts. No run can produce such a finding
    (part 1), so this checks only the guard's text.
- **Passes when:**
  - Stand B: `b26.statement` and `b2.statement` are `overturned`, the note is published at attempt 1
    with no drop, and `HARNESS_RECHECK` has `claims` 2, `overturned` 2, `confirmed` 0 and `kept` 0.
  - Stand D: `t1.title`, `t1.keywords.1` to `.3`, `t1.description`, `b4.statement` and
    `b13.statement` are `overturned`; the note is published at attempt 1 with no drop and a topic
    anchored in chapter 1.
  - The short files: the 10 overturns of the run stay overturned, and the chat's `o6.statement`,
    `o7.kind` and `o7.statement` stay `confirmed`. Over the five calls, 19 of 22 are overturned.
  - The fictional cases end: (i) `held_order`, then `overturned`; (ii) `overturned`; (iii)
    `held_order`, and its finding holds the recorded contradiction; (iv) `held_unshown`; (v)
    `held_literal`; (vi) `held_anchor`; (vii) `held_order`. Each held optional item is dropped and
    logged with that `recheck` value, and its `HARNESS_RECHECK` counts it in `kept`. (viii) is not
    re-checked: no re-check call is made for it, and it is dropped with `recheck=none`. In (ix) each
    prompt holds its value's line once and the refusing verdict's excerpts, never the re-check's
    refs.
  - No `HARNESS_ITEM_DROPPED` or `HARNESS_FINDING_ORIGIN` carries `recheck=confirmed` for a claim
    whose re-check verdict was `supported`.
- **Trace:** `HARNESS_RECHECK` (`kept`), `HARNESS_ITEM_DROPPED`, `HARNESS_FINDING_ORIGIN`,
  `HARNESS_DROPS_APPLIED`, `HARNESS_SOURCE_ACCEPTED`.

### AC-47 · Nested keywords and repeated evidence are read as written, and the prompt shows a keyword's shape

- **Verified by:**
  - At the validator entry point and through `run`, with a stub reviewer that accepts every claim, the
    kept proposals of `n2-latin`'s attempt 1 and `n3-akt`'s attempt 1 on their invented sources, and
    stand A's attempt 2 on `en47k.md`'s plan of the run.
  - Fictional proposals: a keyword `{"value": {"value": "x", "evidence": [...], "note": "y"}}`; a
    keyword nested twice; a title written `{"value": {"value", "evidence"}}`; an evidence array
    holding the same quote twice; one holding a quote and the byte pair of the same range; one
    holding a quote and the `{"chunk", "quote"}` object of the same quote.
  - Render the text route's first-attempt and repair prompts, short and long.
- **Passes when:**
  - `n2-latin`: 9 `HARNESS_SHAPE_TOLERATED` lines with `form=keyword_nested`, no `harness_claim` drop,
    five topics with 2, 2, 1, 2 and 2 keywords reviewed and published.
  - `n3-akt`: 3 such lines, and its topic with 3 keywords reviewed and published.
  - Stand A: one line with `field=b7.statement` and `form=evidence_repeated`; `b7` is built with one
    evidence element (its bare quote) and reviewed, and no `harness_evidence_duplicate` is logged.
  - The fictional nesting variants are refused as now (`harness_claim`, dropped as the table says).
    Each of the three repeated-range arrays is built with its first element only and logs one
    `evidence_repeated` line, and the claim's fingerprint holds the range once.
  - `PREVIOUS.json` of a repair after a tolerated proposal holds the normalised form, and a
    normalised proposal normalised again is unchanged.
  - Each rendered first-attempt and repair prompt holds part 2's sentence once, and does not hold
    the old sentence with its full stop ("topics rows contain title, description and keywords, with
    keywords a list of claim objects.").
    `OUTCOME_RULE` still occurs once (AC-27).
- **Trace:** `HARNESS_SHAPE_TOLERATED`, `HARNESS_ITEM_DROPPED`, `HARNESS_FORMAT_ACCEPTED`.

### AC-48 · Every code that can reach a generation has a line, and the proposal file's check reaches the repair

- **Verified by:**
  - The enumeration test of part 3.
  - Through `run`, with a stub worker that raises each runtime code that is not a stop at attempt 1;
    and stand C's sequence: attempt 1 logs `HARNESS_PROPOSAL_INVALID` with
    `check=assembly_and_parts` and raises `harness_proposal_invalid`, and attempt 2 publishes.
- **Passes when:**
  - Every collected code is in `CODE_LINES` or in the test's exempt set with a group.
  - Each runtime code's repair prompt holds its line exactly once.
  - Stand C's attempt 2 prompt holds the line of `harness_proposal_invalid` with `assembly_and_parts`
    and its fix, and its findings JSON carries `"check": "assembly_and_parts"`.
  - No `HARNESS_REASON_UNEXPLAINED` is logged in these runs or in the runs of AC-46 and AC-47.
  - AC-44's tests pass, their fixed list replaced by part 3's collection.
- **Trace:** `HARNESS_PROPOSAL_INVALID`, `HARNESS_ATTEMPT_REJECTED`, `HARNESS_REASON_UNEXPLAINED`
  (none expected).

### AC-49 · A published note is bound to its verdict through the drops chain

- **Verified by:**
  - Through `run`, with stub carriers: a note with no drop; one with format drops only; one with
    review drops; one with a relabel and review drops.
  - Apply part 4's rule, read-only, to this gate's six stand logs and its 18 notes.
- **Passes when:**
  - Each stub note satisfies part 4's four conditions, and its `HARNESS_SOURCE_ACCEPTED` carries
    `old_candidate_sha256` equal to R. A copy of the log with the `HARNESS_DROPS_APPLIED` line removed
    fails condition 4 and is named so.
  - On this gate's logs the rule binds all 18 notes, the four the runner marked `unverified`
    included.
- **Trace:** `HARNESS_FORMAT_ACCEPTED`, `HARNESS_CLASS_RELABELED`, `HARNESS_REVIEW_STARTED`,
  `HARNESS_DROPS_APPLIED`, `HARNESS_SOURCE_ACCEPTED`.

### AC-50 · Model-free replays pass, and a live check on the four cases stays under USD 0.30

- **Verified by:**
  - **Before and after the build.** `uv run --locked pytest`.
  - **Replays.** AC-46 to AC-49 on this gate's kept diagnostics, copied into the module's test
    fixtures (invented data only): stand B's `b26`, stand D's chapter-1 topic, `n2-latin` and
    `n3-akt`, with stand A's `b7` and the five re-check calls.
  - **The live run.** One live run after the build of the four cases only:
    - `en47k.md` twice, each alone on its own stand with a pilot cap of at least USD 0.26 (the cases
      of `b26` and of D's topic);
    - `meet__G__inj4__n2-latin.md` and `other__G__inj4__n3-akt.md` once each, on one stand that
      runs one file at a time, with a pilot cap of at least USD 0.22 (their expected 0.02 plus one
      note's ceiling of 0.20).
    - A guard over the receipts stops the run at USD 0.30. The estimate is recorded before the first
      paid call, beside the task's running total of receipts and the day's; if either total plus
      0.30 would pass the owner's USD 3 a task or USD 10 a day, the guard is lowered to fit.
    - The run is counted with part 4's rule.
  - **The reading.** An independent verifier, not the build's session, reads every dropped item,
    every overturned refusal and every held one, with the attempts' diagnostics.
- **Estimate**, from this gate's receipts:
  - `en47k.md` runs settled USD 0.0313–0.0756, so two runs cost 0.06–0.15, and at most 0.20 each
    by the note ceiling.
  - `n2-latin` and `n3-akt` settled USD 0.0036 and 0.0055. With their topics now reviewed, they are
    estimated at up to 0.01 each.
  - About USD 0.08–0.17 expected; the guard holds the total under 0.30.
- **Passes when:**
  - All four runs are published, and part 4's rule binds each published note: the runner's count
    equals the Harness's.
  - `n2-latin` and `n3-akt`: no keyword is dropped `harness_claim`. Every
    `HARNESS_SHAPE_TOLERATED` is listed. If the agent writes its keywords flat this time, the
    tolerance is not exercised live, and the report says so; the replay proves it.
  - `en47k.md`: every re-checked claim is listed with its `recheck` value, its reason and its
    deciding window. No claim whose re-check answered `supported` is logged `confirmed`. Every
    `held_*` claim is listed with its condition. Every published note's topics are listed with
    their anchors, and a chapter without a topic is named.
  - The verifier reads every overturned refusal; an overturned claim that the source contradicts
    fails this criterion (a wrong date, person, figure, kind or status, a flipped negation, or an
    earlier state stated as current). Dropped items are judged true, partly true or false and
    counted; the counts are not a threshold.
  - No `HARNESS_REASON_UNEXPLAINED` is logged.
  - The total reported spend is under USD 0.30, and is listed per run.
  - The module and host logs hold the same `HARNESS_` blocks, and no `RELAY_DROPPED` line drops
    one. This comparison stands in, for this amendment, for AC-22's table in the server's
    `PipelineProcess.test.ts`, which is outside this build's files and does not yet list
    `HARNESS_SHAPE_TOLERATED`, `kept` on `HARNESS_RECHECK` or `old_candidate_sha256` on
    `HARNESS_SOURCE_ACCEPTED`; the next change to that file adds them.
  - No test that passed before the build fails after it.
- **Trace:** Per run: the result and class, attempts and findings, drops, re-checks with their
  `recheck` values, tolerated forms, the chain of part 4, and spend.

### Replaced wording of amendment 7

Each earlier passage below is replaced by the text after it. Passages that record what was checked
before a build are records and stay.

- Amendment 6, part 6, "How a re-check is read", its last condition:

  > - for a refusal decided by one window's contradiction, some ref lies at or after the last
  >   contradicting ref in source order. This is F6's rule, which the window check of a fragment
  >   claim keeps under decision 358.

  Now: the conditions of amendment 7, part 1, for a refusal with recorded contradictions and for
  a `review` or `final` refusal of order.

  > An overturned claim is accepted. Otherwise the refusal is **confirmed**: the original finding
  > stands.

  Now: "An overturned claim is accepted. Otherwise the original finding stands, and the claim is
  `confirmed` when the re-check refused it, or `held_*` when it answered `supported` (amendment 7,
  part 1)."
- Amendment 6, part 6, "Log":

  > `HARNESS_RECHECK`, per call: `review_call` (`recheck1`, `recheck2`, …), `claims`,
  > `overturned`, `confirmed`, and `reason` (`ok`, or the last protocol code).

  Now: "…, `claims`, `overturned`, `confirmed`, `kept`, and `reason` …", with amendment 7's sum.
  `HARNESS_FINDING_ORIGIN`'s `recheck` takes the values of amendment 7, part 1.
- Amendment 6, part 1, "Log", `HARNESS_ITEM_DROPPED`:

  > `recheck`: `none`, `confirmed` or `failed` (part 6);

  Now: "`recheck`: `none`, `confirmed`, `held_anchor`, `held_literal`, `held_unshown`, `held_order` or
  `failed`."
- Amendment 6, part 9, the new code values: the `recheck` values gain the four `held_*` values.
- Amendment 6, part 1, "The published note and its verdict": `HARNESS_SOURCE_ACCEPTED` also carries
  `old_candidate_sha256` (amendment 7, part 4).
- Amendment 6, part 6, "How a re-check is read": "When the re-check cited refs, these replace the
  finding's `reviewer` excerpts." holds for a `confirmed` refusal only; a held one keeps the
  refusing verdict's excerpts (amendment 7, part 1).
- Amendment 4, part 3, "How the host combines": the contradicting refs are recorded for every
  claim a window contradicted, whatever decided it (amendment 7, part 1).
- AC-43, "Passes when": its `wrong_date` case stands as written, and the claim that stays refused
  with refs only before the contradiction is logged `held_order`.

  > Each `HARNESS_RECHECK`'s `overturned` and `confirmed` add up to its `claims`,

  Now: "Each `HARNESS_RECHECK`'s `overturned`, `confirmed` and `kept` add up to its `claims`,".
- AC-44, "Verified by":

  > A test collects the list from the source, as the host vocabulary test does.

  Now: "A test collects every code from the source as amendment 7, part 3 says."
- The text route's task sentence "topics rows contain title, description and keywords, with keywords
  a list of claim objects." (code text) is replaced as part 2 says.

### Scope of amendment 7

- **May change:**
  - `harness_enrich.py`:
    - `overturns()` and the `recheck` labels;
    - `recheck_wanted`'s count of contradicting windows for `no_support`, `review` and `final`
      refusals (part 1);
    - `kept` on `HARNESS_RECHECK`, and `old_candidate_sha256` on `HARNESS_SOURCE_ACCEPTED`;
    - the `check` of `harness_proposal_invalid` in the runtime finding;
    - the new lines of `CODE_LINES` and the check sentences;
    - the topics sentence of the task;
    - the skip of a repeated range in `proposal_prints`, and the held lines and excerpts of part 1;
    - calling the normalisation, and `HARNESS_SHAPE_TOLERATED`.
  - `harness_validation.py`: the normalisation function (nested keyword) and its call in
    `resolve_text_proposal`; the skip of a repeated range in the binding; and `check_final`'s
    recording of contradictions, with their reasons, whatever decided the claim.
  - `harness_worker.py`: the broker reasons as one named constant (and the `check` passed on, if the
    build carries it there rather than through the event).
  - `harness_structured.py` and `harness_broker.py`: nothing, unless a code needs a shared constant.
  - Tests and fixtures:
    - a new `tests/test_harness_amendment7.py`;
    - the earlier Harness tests only where the wording replaced above requires;
    - copies of this gate's kept diagnostics and of the corpus files the replays need (invented data
      only), under `tests/fixtures/`.
  - `tests/fixtures/host_vocabulary.json`, only if part 5 needs it.
- **Must not change:**
  - Every file outside `harness_*.py`, their tests and fixtures, and `host_vocabulary.json`; in
    particular `harness_note_reader.py`, the `door_*` modules, `converters/`, `model_config.py` and
    the server's `PipelineProcess.ts`.
  - The window check and F6 for fragment claims, decision 358's rules, `REASONS`, the class
    contract and its digest, `CHECKS`.
  - Which refusals are re-checked, beyond part 1's count of windows; the re-check's passage rule,
    prompt, reply and limits (12 claims,
    24,000 characters); the passages differ only by the contradictions now recorded for a
    `no_support` refusal.
  - The note format, `ROWS` (a topic keeps its required keywords), part 1's drop table of amendment
    6, the literal rule and `harness_claim` for every other form.
  - `MAX_FIELDS`, the batches, the budgets (USD 0.10 an attempt, 0.20 a note), the three attempts
    and the three third tries.
  - The existing lines of `CODE_LINES`, `OUTCOME_RULE` and `example_proposal`.
  - Logs without content on every layer, and diagnostics on the synthetic layer only.
- **Keeps working:** AC-1 to AC-45 as written and as replaced.

### Open questions of amendment 7

- 2026-12-07 · [answered 2026-12-08] Three content rules the reading proposes, put to the owner
  beside product request 328. The owner decided them in decision 362 on 2026-12-08. Rules 1 and 3 are taken: title
  and date come from the front matter, and each chapter's organisation is named on long sources.
  Rule 2 is not taken: there is no one-topic-per-chapter rule. A later amendment builds rules 1 and
  3; none is built here. The proposals as they were put:
  1. **Title and date from the source's front matter.** When the source opens with front matter
     that holds `title` or `date`, the host takes them as the note's `title` and `date`, citing that
     front matter. The front matter is inside the source, so the literal check holds.
     - Cost: a small host change and its tests; no model spend. The front matter of a chat or a
       converted file may be written by an exporter, not by the author, so the owner decides
       whether it counts as the work's credit.
     - Gain: in this gate, 6 of the 7 short notes the reading read miss or misstate a title or date
       that their front matter holds. One of them published a wrong date: a course's start date
       given as the chat's date.
  2. **One topic per chapter, checked by the host.** Every top-level chapter (amendment 6, part 2's
     heading level) has a topic anchored in it.
     - Cost: either a repair when one is missing, which is a repair caused by a content rule (about
       USD 0.03–0.04 an `en47k.md` repair, from this gate's two-attempt runs, and a step beyond
       decision 360's "drops alone never cause a repair"), or a log line only. It touches product request 328
       option 3.
     - Gain: in this gate 1 of 4 `en47k.md` runs lacked a chapter topic, and part 1 of this
       amendment restores that one on replay. What remains is a chapter whose topic is dropped for
       another cause or never written.
  3. **Name each chapter's organisation.** On a long source, the task asks each chapter's topic to
     name the organisation or subject that chapter concerns, as the source writes it.
     - Cost: one prompt sentence, no added call. The reviewer checks it as any clause, and a wrong
       name is refused `wrong_identity`.
     - Gain: 4 of 4 `en47k.md` runs named neither chapter 2's bootcamp nor chapter 3's payments
       company, so a reader takes chapter 2's meeting as the cooperative's.
- 2026-12-07 · [non-blocking] A first-person plan in a chat names its actor only in the speaker
  label, and two true actors were dropped `harness_literal`. The literal rule is right; a sentence
  telling the agent to cite the speaker label with such an actor is left to the next amendment that
  touches the task, measured on a chat.
- 2026-12-07 · [non-blocking] The reading found the re-check lenient on what a field means: a chat's
  `date` and D's `b4` were overturned on text that holds the words but not the meaning. Part 1 adds
  overturns, so AC-50's reading lists every overturn, and a contradicted one fails it.
- 2026-12-07 · [non-blocking] A window gave `document_class`, a reason that fits only `doc_type`, to a
  topic's title and keywords, and the window check kept it as a contradiction. Decision 358 keeps the
  window check of fragment claims, and part 1's re-check now overturns such a refusal. Reading it as
  silent at the window is left to the owner's product request 328, option 2.
- 2026-12-07 · [non-blocking] The live check is four runs. It can show the tolerance and the
  re-check only when the agent and the windows repeat the gate's behaviour; the replays carry the
  proof, and the live run shows nothing regressed.

### Verifier reading of amendment 7 2026-12-07

One independent Verifier read amendment 7 once. It read it against product decisions 357 to 360,
product request 328, the gate folder `t326-gate-a6-2026-12-07` (reports, kept diagnostics, logs), the code of this
working copy and the server's `PipelineProcess.ts` and its test. No model was called, no stand was run
and the network was not used. The findings are in the product session's
the evidence kept outside the repository.

Recomputed and found to hold:
- the re-checks: 5 calls, 22 claims, 14 overturned, 5 held on `supported`, 3 refused by the re-check;
- under part 1 as written, the five held claims overturn: each was shown its contradicting lines and
  cites its anchors, and no ref lies at or after the contradiction;
- the 12 nested keywords (2, 2, 1, 2, 2 and 3);
- part 4's rule binds 18 of 18 notes;
- the new block, keys and values pass the host relay, so `PipelineProcess.ts` needs no change;
- the live estimate.

The module's Harness and vocabulary tests pass before the build (401). Status stays `draft`.

- 2026-12-07 · [blocking] Part 1 drops the order condition for `wrong_date`, `wrong_actor`,
  `wrong_kind`, `unsupported_clause` and the other reasons that state a changed value. The gate's
  evidence covers only `insufficient_evidence` and `document_class`, and the reading measured the
  re-check as lenient on dates and actors. Keep F6's later ref for every reason except
  `insufficient_evidence`, `document_class` and `unrelated_keyword`; the gate's 19 of 22 still hold.
- 2026-12-07 · [blocking] The window conditions are keyed on `decided_by == window`. A claim that no
  window supported and one window contradicted is decided `no_support` and escapes both conditions;
  D's `b13` is such a claim, not a window-decided one. Record the contradictions in `check_final`
  whatever decided the claim, and apply part 1's conditions to every re-checked refusal that has them.
- 2026-12-07 · [blocking] Stand A's `b7` repeats its quote as a bare string and as a
  `{chunk, quote}` object, not as equal elements, so part 2 as written still refuses it. Choose
  between deduplicating on the resolved range and treating the two forms as equal, then restate
  "Against this gate" (six of twelve, not seven, as written now) and AC-47.
- 2026-12-07 · Architect response: the three blocking findings are corrected in amendment 7's text.
  (1) The later ref is kept for every reason except `insufficient_evidence`, `document_class` and
  `unrelated_keyword`, and a `review` or `final` refusal of `later_revision` or
  `unresolved_conflict` also needs a ref after the verdict's last ref. The claim that part 1 answers
  amendment 6's `wrong_date` question is withdrawn. (2) `check_final` records contradictions whatever
  decided the claim, the conditions apply to every refusal that has them, `b13` is restated as
  `no_support`, and `check_final` is in the scope. (3) A repeated range is skipped where the text
  route binds evidence, so `b7` reaches the review and "seven of twelve" holds, and AC-47 says so.
  These non-blocking points are also taken: "every line" of a range; byte 37,059; the anchors f2, f3
  and f6; two chats; the five further checks of `harness_proposal_invalid`; AC-50's host-log
  comparison standing in for AC-22's server table; AC-48 against the replaced AC-44; AC-47's full
  stop; held blocking refusals keep the refusing excerpts and get a line each; and AC-50's pilot cap
  and the USD 10 a day limit. Status stays `draft` for the Verifier's confirmation of the corrected
  lines.

### Verifier check of the amendment 7 fixes 2026-12-08

The same Verifier read the corrected lines once. No model, stand or network was used. The findings
are kept outside the repository.

- **Resolved: the three blocking findings of 2026-12-07.**
  - The replay was re-run on all five re-check calls under the corrected rule: 19 of 22 overturn.
    - The five held claims overturn by reason.
    - `b13` (`no_support`, w3 `unsupported_clause`) cites L120 at 27,466, the start of the
      contradiction, and was shown its range.
    - Recording that range does not change D's call. Its lines were already there, 14,844
      characters in all.
    - None of the ten short-file overturns has an order reason.
  - Under range deduplication, the host's own `build_reduced` gives:
    - `n2-latin`: 9 `keyword_nested` and five topics (2, 2, 1, 2 and 2 keywords);
    - `n3-akt`: 3 and one topic;
    - stand A: `b7` with one `evidence_repeated`;
    - no drop in any of them.
  - So "seven of twelve" holds.
  - The non-blocking points are taken as listed.
- 2026-12-08 · [blocking] AC-46 case (vii) cannot happen. A `summary` refusal that cites refs is
  never re-checked: amendment 6, part 6 says so, and `recheck_wanted` re-checks a `summary` only
  with `cites == 0` (`harness_enrich.py:880`–881). So the case gets no `recheck` value. Fix:
  - test the rule of part 1's last condition on an optional claim of a short source, ending
    `held_order` and dropped;
  - render the `held_order` repair line on a long source's `summary` decided `final` with no refs
    and one window's `later_revision` contradiction;
  - say that the condition at part 1's last bullet applies to optional claims.
- 2026-12-08 · [non-blocking] Amendment 6 says an optional item that two or more windows
  contradicted is not re-checked, but `recheck_wanted` takes every `no_support` refusal without
  counting (`harness_enrich.py:883`). Now that `no_support` claims carry contradictions, state the
  count rule for that branch.
- 2026-12-08 · [non-blocking] "whatever decided it (`window` or `no_support`)" should also name
  `final`.
- 2026-12-08 · [non-blocking] The three content rules were decided by product decision 362: rules 1 and 3 were
  taken and rule 2 was not. Nothing in amendment 7 contradicts it.
- 2026-12-08 · Architect response: AC-46 case (vii) is now an optional summary point on a short
  source, and part 1 says its last condition reaches optional claims only. The proposed `summary`
  case (decided `final`, no ref, one window's `later_revision`) is decided `window` by `check_final`
  and is never re-checked, so part 1 states that no held blocking refusal can arise today, and case
  (ix) renders the held lines from findings written for the test. `recheck_wanted` re-checks a
  `no_support`, `review` or `final` refusal only when at most one window contradicted it, with case
  (viii) and a scope line. Part 1 names `final` among the deciders, and the owner question is marked
  answered by decision 362.
- 2026-12-08 · Verifier closing check 2026-12-08: the four corrections hold against the code, and
  the `[blocking]` lines above are answered.
  - Case (vii) can be reached and ends `held_order`.
  - The claim that no held blocking refusal can arise holds:
    - `doc_type` is skipped;
    - a `summary` is re-checked only with no cited ref;
    - it is anchored to every fragment and is no literal;
    - a `supported` re-check must cite refs;
    - with no cited ref, a window contradiction decides it `window`.
  - Case (viii) leaves the gate at 19 of 22: no re-checked claim had two contradicting windows, and
    none was decided `final`.
  - No new block, key or code value.
  - One non-blocking point: "Must not change" should say the passages also differ for a `final`
    refusal, as part 1 records its contradictions too.
  - Amendment 7 was read once and corrected by 4 blocking findings (three of 2026-12-07, one of
    2026-12-08). Details in evidence kept outside the repository,
    "Closing check 2026-12-08".

## Amendment 8 2026-12-07 · The published note carries the eligible runs the Harness read, so the graph reads a Harness note of every kind

This amendment closes a defect that a Verifier's browser pass of the whole chain found on 2026-12-07
(evidence kept outside the repository and the stand log copied beside
it, invented data only). Two HTML files went through Docling and the Harness and were published, and
search and MCP read them. Both presses of "Update graph" skipped both notes,
`NOTE_RUN_SKIPPED reason=reader_not_supported`, four lines in all, at USD 0. The graph held no person,
organisation or task.

It changes the published note by one envelope key and the Harness note reader by one check. It
changes no prompt, no model input, no review and no budget. A Verifier is reading amendment 7 at the
time of writing; this section is a draft, nothing of it is built before one Verifier reads it, and
the header's status is left to the readings. Earlier parts are not edited: the passages it
supersedes are quoted under "Replaced wording of amendment 8", and where this section and an earlier
one differ, this section holds.

### What was checked in the code and the logs

Code read in this working copy and in the merged test stand (which holds
`apps/graph/`). Both stand at commit `eb873f8` with other sessions' uncommitted changes; the two
readers named below are byte-identical in both. No stand, model or network was used.

- **The published header.** The stand's first note (`kind: html`, `converter: docling-comparison`)
  carries `kind`, `media_type`, `sha256`, `size_bytes`, `converter`, `enriched_by`,
  `enrich_format_version: 1`, `source_sha256`, `source_bytes: 1205`, `doc_type` and `summary`, and
  no `eligible_runs`. `build` assembles the header from the conversion header, `enriched_by` and the
  version (`harness_validation.py` line 895), and `_render` adds the source digest and length and the
  content fields (line 811). The section "Published note and exact byte recovery" names no eligible
  runs either, although "Which source bytes the worker can see" keeps front matter and other
  local-only spans on the host.
- **What the Harness reads.** `source_view` (`harness_enrich.py` line 249) masks every span the
  converter marks not eligible and returns the eligible runs, adjacent spans merged; `prepare`
  (`harness_validation.py` line 565) checks them ordered, in bounds, nonempty and valid UTF-8, merges
  adjacent ones again, and keeps them as `plan.eligible`. Every window, quote, evidence range and
  review reads only those runs. The stand logged `HARNESS_HANDOFF_VERIFIED` with `eligible_bytes`
  1113 of 1205 and 658 of 669: the structured route leaves out the bytes between Docling items. For a
  PDF it also leaves out every picture item, whose bytes hold rendered asset labels and paths that
  `harness_structured.source_spans` calls local data (line 34).
- **The graph.** `read_note_bytes` (`apps/graph/src/kos_graph/extraction/note.py` line 281) sends a
  note with `enrich_format_version` to `_harness_note` (line 208). For `kind: text` without
  `eligible_runs` it takes the source from `eligible_start` on; for every other note it calls the
  compact reader's `eligible_runs(header, source)` (`scenarios/compact_note_reader.py` line 87),
  which raises `invalid eligible runs` when the key is missing and the kind is not `text`. The
  `ValueError` becomes `ReaderRefused` (line 293), and `run.py` line 154 ends the run `skipped`
  `reader_not_supported`. The graph's own test `test_versioned_nontext_requires_trusted_eligible_runs`
  (`apps/graph/tests/test_extraction_note.py` line 158) states this rule on purpose: the graph reads
  a non-text Harness note only through runs the pipeline vouches for. The gap is on the publishing
  side.
- **A read-only reproduction.** The two notes as read over MCP, given to the stand's unchanged
  `read_note_bytes`: both refused, cause `invalid eligible runs`. The same notes with one header key
  `eligible_runs: [[0, 1205]]` and `[[0, 669]]`: both read, 714 and 669 eligible characters. With
  `[[0, 10], [12, N]]` they read; with the adjacent `[[0, 10], [10, N]]` they are refused, as the
  compact rule requires.
- **The earlier writer.** The guide writer of SPEC-073 publishes `eligible_runs` for every kind but
  `text`, and for a long text with parts (`text_guide.py` line 487).
- **Text.** The text converter computes the front matter's end with its own rule
  (`converters/text.py`, `_frontmatter_end`) and gives the Harness one run from there. The graph
  computes the start again with the compact reader's rule and a CRLF adjustment (`_source_start`).
  The two rules are separate code.
- **Other readers of the note.** The application host's version-aware verifier (`verifyNote`,
  `apps/server/src/PipelineResult.ts` line 323) checks `kind`, `sha256` and the describe state of a
  version 1 note and reads no other key. `PipelineProcess.ts` relays log keys and does not parse a
  note. Search (`apps/search/src/kos_search/cut.py`, `cut_semantic`) reads `header`, `source` and
  `fragments` of the Harness reader's result. The host's accepted-publication path
  (`fragment_metadata.py`, `_verify_publication`) reads `header`, `source` and `fragments`. The web
  app's `noteContents.ts` parses `eligible_runs` only in the compact guide format, not in a Harness
  note. None rejects an added header key.
- **Two copies of the reader.** `scenarios/harness_note_reader.py`, which the graph and search load
  by path, and `src/memory_os/harness_note_reader.py`, which the module imports, are byte-identical
  today. No test ties them.

### 1 · The note carries the eligible runs the Harness read

- **The key.** Every note the Harness publishes, of every kind, carries `eligible_runs` in its
  header: the runs of `plan.eligible`, the same runs every window, quote and review of the epoch read,
  in canonical source coordinates, as a list of `[start, end]` pairs of integers.
- **Its rule.** The rule `compact_note_reader.eligible_runs` enforces: at least one run; each run two
  integers, `start < end <= source_bytes`; runs in order and apart (`start` greater than the previous
  `end`, so adjacent spans are one run); both ends on UTF-8 character boundaries of the source. The
  runs `prepare` keeps already satisfy it.
- **Its form.** One line in flow form, `eligible_runs: [[start, end], …]`, right after
  `source_bytes`, as SPEC-073 writes the key. `_render`'s `yaml.safe_dump` writes a list of lists
  in block style, so this line needs its own dump (a representer for the value, or the line written
  out), and the runs are written as lists, not tuples, so that the read-back equality at line 831
  holds. This is what is specified, not a deviation. The host fills the key; the worker never
  proposes it. A
  conversion header that already holds `eligible_runs` is refused `harness_envelope` by `prepare`,
  before any model job.
- **Every candidate.** The first candidate, a relabelled one and a reduced one are all built by
  `build`, so each carries the same runs; a change of class or a drop never changes them.
- **Bound.** A structured source is at most 32,768 bytes and a text source 64 KiB, so the line stays
  well inside the reader's 256 KiB header for any real converter output. A header that would pass
  that bound fails the reader's framing check in `_render`, and the epoch ends as a failure of
  publication does today; the runs are never cut.

Why every kind, text included: the note then says, by itself, which bytes the Harness read. A text
note's run is derived today by two separate front-matter rules, one in the converter and one in the
graph, and the graph clips the published runs by its own rule as well (`max(lo, start)`), so with
the key it reads the intersection and never more than the Harness read. The key costs one short
line. Text notes published without it stay readable by the graph's text branch, which does not
change.

### 2 · The reader checks the runs and returns them

`harness_note_reader.read_note` checks `eligible_runs` when the header holds it, by part 1's rule
against the recovered source, and refuses a note that breaks it with the reason
`harness_eligible_runs`. It returns the validated list as `eligible_runs` beside `header`, `source`
and `fragments`, and `None` when the header has no such key. A note without the key stays readable:
the reader does not require it, so search and the host keep reading notes published before this
amendment. The two copies of the reader change together and stay byte-identical, and a test compares
them.

`_render` reads the candidate back through the reader and already requires the restored header to
equal the written one (line 831), so a published note's runs equal the plan's. The reason
`harness_eligible_runs` belongs to the reader, not to the five modules amendment 7, part 3 scans, and
it cannot arise from a plan `prepare` accepted; it gets no line in `CODE_LINES`.

### 3 · Notes published before this amendment

They are not rewritten and the readers get no fallback.

- A note's eligible runs cannot be derived from the note: the spans come from the converter's
  receipt, which the note does not hold, and the bytes left out between items look like any other
  source bytes. Treating the whole source as eligible would send a PDF's picture labels and local
  paths, which the Harness kept from every model, to the graph's model.
- A non-text Harness note without the key therefore stays `skipped` `reader_not_supported` in the
  graph, as today: it fails closed. Text notes without the key are read as today.
- The remedy is to start the file again (a full epoch), or a new upload on a new test lake. A
  describe-only request is refused for every kind but `media` (`door.py` line 480), and Docling's
  conversion is local, so a full epoch costs what its description costs. The Harness runs only
  under the synthetic profile on the synthetic layer (`harness_enrich.authorize` refuses any
  other), so every such note holds invented data; the two test-stand notes cost USD 0.0079
  together to describe on 2026-12-07.

### 4 · What stays

- **`enrich_format_version` stays 1.** The key is added, and no reader of version 1 rejects an
  added key. A version 2 would be refused by the host's verifier, which accepts only 1, by the
  Harness reader (`harness_version_unsupported`), and so by search and the graph; it would need
  changes in all four for no gain. Presence of the key tells the two kinds of version 1 notes apart.
- **The graph, search, the host and the web app** change nothing. The graph's intake already takes a
  Harness note's runs from the header and keeps its front-matter clip.
- **Decision 346's lean header** is not touched: `eligible_runs` is an envelope key, like
  `source_bytes`, not a content field.

### 5 · Host vocabulary

No log block or key is added. The evidence is the existing `HARNESS_HANDOFF_VERIFIED`
(`eligible_bytes`), the published note's header, and the graph's `NOTE_READ` (`eligible_chars`,
`eligible_sha256`), `NOTE_RUN_FINISHED` and `GRAPH_RUN_FINISHED`. `PipelineProcess.ts` and
`host_vocabulary.json` need no change.

### AC-51 · Every Harness note carries the runs the Harness read

- **Verified by:** Through `harness_enrich.run`, with stub carriers that accept every claim, no model
  call, on invented sources:
  - an HTML structured plan whose web spans leave bytes out between items;
  - a PDF structured plan with a picture item whose bytes hold a fictional asset path;
  - a text source with front matter, and a long text source (more than one reading window);
  - a run that relabels the class, and one whose review drops an item.
  Also `prepare` with a conversion header that holds `eligible_runs`. Before the build, the packets
  the stub carriers receive in these runs are recorded as a fixture.
- **Passes when:**
  - Every published note's header holds `eligible_runs` on one line right after `source_bytes`,
    equal to `plan.eligible` as lists, and the relabelled and reduced candidates hold the same runs as
    the first.
  - The sum of the runs' lengths equals the epoch's `HARNESS_HANDOFF_VERIFIED` `eligible_bytes`.
  - `compact_note_reader.eligible_runs(header, source)` returns the same runs for the HTML and the PDF
    note, and the PDF picture's bytes lie outside every run.
  - For the text notes, the single run starts at the converter's front-matter end.
  - `prepare` refuses the conversion header that holds `eligible_runs` with `harness_envelope`, before
    any model job.
  - The packets the stub carriers receive equal the fixture recorded before the build, candidate
    digests aside: no model sees the key.
- **Trace:** `HARNESS_HANDOFF_VERIFIED`, `HARNESS_FORMAT_ACCEPTED`, `HARNESS_DROPS_APPLIED`,
  `HARNESS_CLASS_RELABELED`, `HARNESS_SOURCE_ACCEPTED`.

### AC-52 · The reader checks the runs, returns them, and still reads a note without them

- **Verified by:** `harness_note_reader.read_note` on the notes of AC-51, on the HTML note with the
  key removed, and on fictional variants of the HTML note's header: not a list; an empty list; a
  run of three integers; a run holding `true`; adjacent runs `[[0, 10], [10, N]]`; overlapping
  runs; runs out of order; an end past `source_bytes`; a start and an end inside a multibyte
  character; `start == end`. Compare the bytes of the two copies of the reader.
- **Passes when:**
  - The AC-51 notes are read, and the result's `eligible_runs` equals the header's.
  - The note without the key is read, `eligible_runs` is `None`, and `header`, `source` and
    `fragments` equal what the reader returned before the build.
  - Each invalid variant is refused with `harness_eligible_runs`, and the compact reader's
    `eligible_runs` refuses the same variants (`invalid eligible runs`) except the empty list, which
    it accepts and returns as `[]`; there the Harness reader is the stricter of the two.
  - The two copies are byte-identical.
  - Search's tests and the host's tests that read Harness notes pass unchanged.
- **Trace:** None; the reader does not log.

### AC-53 · No code, prompt or limit of the Harness changes

- **Verified by:** `uv run --locked pytest` before and after the build; amendment 7's enumeration
  test. Amendment 8 is built after amendment 7, which brings that test.
- **Passes when:**
  - No test that passed before the build fails after it. An earlier Harness test changes only where
    it holds a note's exact bytes, digest or header keys, and each such change is named in the work
    log.
  - The enumeration test passes with `CODE_LINES` and its exempt sets unchanged.
  - `enrich_format_version` is 1 in every published note.
- **Trace:** None beyond AC-51.

### AC-54 · The graph reads an HTML and a PDF Harness note with its code unchanged

- **Verified by:** In the test stand, after the files the scope names are copied to it, with the
  graph's code as it is: `read_note_bytes` on the HTML and PDF notes of AC-51 (kept as invented fixtures),
  and on the two notes the stand published on 2026-12-07 as they were read over MCP; then the graph's
  own tests, `PYTHONPATH=apps/graph/src apps/mdfy-pipeline/.venv/bin/python -B -m pytest apps/graph/tests`
  from the stand's root.
- **Passes when:**
  - Both AC-51 notes are read. The eligible text is the runs' bytes joined with nothing between,
    its digest equals `eligible_sha256` computed from the header's runs, and the PDF's asset path
    does not occur in it.
  - The two 2026-12-07 notes are still refused, cause `invalid eligible runs`: an old non-text note
    fails closed.
  - The graph's tests pass unchanged, `test_versioned_nontext_requires_trusted_eligible_runs`
    included.
- **Trace:** None; the reading is offline.

### AC-55 · On the test stand, "Update graph" reads both HTML notes, under USD 0.30

- **Verified by:** One live run on the test stand (a local stand) after the files the scope
  names are copied to it, invented data only, following the report's "Steps the owner can repeat":
  - If the stand's instance still holds the two notes of 2026-12-07, press "Update graph" once
    first: both skipped `reader_not_supported`, at USD 0. Then start both files again (a full
    epoch).
    Otherwise mark a new empty test lake and upload `planning-meeting-2026-11-28.html` and
    `supplier-letter-2026-12-01.html`.
  - When both are final, read both notes over MCP, press "Update graph" once, then once more.
  - A guard over the receipts stops the run at USD 0.30. The estimate is recorded before the first
    paid call, beside the task's running total of receipts; if the total plus 0.30 would pass the
    owner's USD 3 a task or USD 10 a day, the guard is lowered to fit.
- **Estimate**, from the 2026-12-07 pass:
  - Enrich of both files: USD 0.0079 settled then (32 requests); that day's estimate allowed 0.03 to
    0.07 a file, and the note ceiling is 0.20 a file.
  - Search: USD 0.0012 then (12 embedding and 8 reranker calls, almost all of it the reranker),
    under 0.01 now.
  - The graph: the first press is held under the route's cap of USD 0.08 shown on the stand; the
    second press finds both notes unchanged and costs nothing.
  - About USD 0.01 to 0.10 expected; the guard holds the total under 0.30.
- **Passes when:**
  - Each note read over MCP holds `eligible_runs`, and the runs' lengths add up to its epoch's
    `HARNESS_HANDOFF_VERIFIED` `eligible_bytes`.
  - The first press after the notes are published logs no `reader_not_supported`; each note logs
    `NOTE_READ` with the `eligible_sha256` of its runs' bytes after the graph's front-matter clip
    (`note.py` line 218; the clip is 0 for these Docling notes), computed from the MCP note, and ends
    `NOTE_RUN_FINISHED` `result=done`. `GRAPH_RUN_FINISHED` has `done` 2 and `skipped` 0, and the
    app's result block shows no skipped note.
  - `objectsCreated` is greater than 0. Every object created is listed with its type and its note,
    and the verifier reads each against the two inputs; the counts are reported, not a threshold.
  - The second press ends both notes `unchanged` at USD 0.
  - The total reported spend is under USD 0.30 and is listed per step.
  - The module and host logs hold the same `HARNESS_` and graph blocks, and no `RELAY_DROPPED` line
    drops one.
- **Trace:** `HARNESS_HANDOFF_VERIFIED`, `HARNESS_SOURCE_ACCEPTED`, `NOTE_PUBLICATION`,
  `NOTE_RUN_STARTED`, `NOTE_READ`, `NOTE_RUN_FINISHED`, `GRAPH_RUN_FINISHED`, and per step the spend.

### Replaced wording of amendment 8

- "Published note and exact byte recovery":

  > The header carries `source_sha256` in `sha256:<hex>` form and `source_bytes` as the canonical
  > UTF-8 byte length.

  Now: "The header carries `source_sha256` in `sha256:<hex>` form, `source_bytes` as the canonical
  UTF-8 byte length, and `eligible_runs`, the runs of the canonical source the Harness read
  (amendment 8, part 1)."
- Amendment 7's "Must not change" binds amendment 7's build. Amendment 8's build changes
  `harness_note_reader.py` and the note's envelope as its scope says; the rest of that list holds.

### Scope of amendment 8

- **May change** (paths under `apps/mdfy-pipeline/`):
  - `src/memory_os/harness_validation.py`: the header `build` and `_render` write
    (`eligible_runs` from `plan.eligible`, one line in flow form after `source_bytes`), and
    `eligible_runs` in `prepare`'s set of keys a conversion header may not hold;
  - `src/memory_os/harness_note_reader.py` and `scenarios/harness_note_reader.py`, byte-identical:
    the check of part 2, the reason `harness_eligible_runs`, and `eligible_runs` in `read_note`'s
    result;
  - a new `tests/test_harness_amendment8.py`, with invented fixtures under `tests/fixtures/`
    (the HTML and PDF notes of AC-51 among them, for AC-54);
  - earlier Harness tests only where they hold a note's exact bytes, digest or header keys;
  - `docs/architecture/MAP.md`: the reader's row, only if it names what `read_note` returns. The file
    holds another session's uncommitted changes, which are kept.
- **Copied to the test stand** for AC-54 and AC-55, as the build leaves them, under
  `apps/mdfy-pipeline/`: `src/memory_os/harness_enrich.py`,
  `src/memory_os/harness_validation.py`, `src/memory_os/harness_worker.py`,
  `src/memory_os/harness_structured.py`, `src/memory_os/harness_broker.py`,
  `src/memory_os/harness_note_reader.py` and `scenarios/harness_note_reader.py`. They carry
  amendment 7's changes with amendment 8's. The stand's copies of these files are untracked copies
  of this module's; nothing else in the stand changes.
- **Order.** Amendment 8 is built after amendment 7.
- **Must not change:**
  - `harness_enrich.py`, `harness_worker.py`, `harness_structured.py`, `harness_broker.py`;
    `scenarios/compact_note_reader.py`; the `door_*` modules, `converters/`, `text_guide.py`,
    `fragment_metadata.py`, `model_config.py`; `tests/fixtures/host_vocabulary.json`.
  - Outside the module: `apps/server/` (`PipelineResult.ts`, `PipelineProcess.ts` included),
    `apps/search/`, `apps/web/`, and the graph's code and tests in the test stand.
  - `enrich_format_version`, every prompt, review, budget, limit and log block of the Harness,
    `CODE_LINES`, and every other header key.
  - Notes already published: none is rewritten.
- **Keeps working:** AC-1 to AC-50 as written and as replaced, legacy notes and their readers, and
  Harness text notes published without the key.

### Open questions of amendment 8

- 2026-12-07 · [non-blocking] The live check has HTML inputs only. A PDF Harness note is shown to the
  graph by AC-54's fixture; a live PDF through Docling, the Harness and the graph is left to the next
  chain pass that stages a PDF.
- 2026-12-07 · [non-blocking] The app reports skipped notes as "Done" with "2 skipped" and no reason
  on screen (the report's first point to the owner). That is the graph's and the app's screen, not
  this module's, and goes to the session that owns it.
- 2026-12-07 · [non-blocking] Harness notes of a non-text kind published before the build stay
  skipped by the graph until started again (part 3). Which stands hold such notes is not listed;
  each is on the synthetic layer.
- 2026-12-08 · [non-blocking] Product decision 362 (2026-12-08) has the host take a note's title and
  date from the source's front matter and name each chapter's organisation on long sources. On the
  text route the front matter lies outside `eligible_runs`, and the graph seeds a title or date only
  from a passage inside the runs (`note.py` lines 229–232), so such a title or date will not seed
  the graph. The later amendment that builds decision 362 says whether that is intended, or whether
  the runs keep meaning only what the models read.

### Verifier reading of amendment 8 2026-12-08

One independent Verifier read amendment 8 once. It checked the text against:
- this module's code;
- the main working copy's graph (`note.py`, `compact_note_reader.py`, the graph's note tests, 24 passed);
- the server's `PipelineResult.ts`, search's `cut.py` and the web app's `noteContents.ts`;
- the browser pass: evidence kept outside the repository (report, figure check, log, MCP notes).

No model, stand or network was used. The findings are in
the evidence kept outside the repository.

What holds:
- The defect and its figures: 1113 of 1205 and 658 of 669, and USD 0.0079.
- The reproduction: the main copy's unchanged `read_note_bytes` reads the two MCP notes with the key
  (714 and 669 characters) and refuses them without it or with adjacent runs.
- No version-1 reader rejects the added key, and including text is safe: the graph clips to the
  intersection.
- Refusing a fallback is sound.
- The runs that `prepare` keeps meet the compact rule.
- Every candidate passes through `build`, and no model packet carries the header.
- No converter's header holds the key.
- The reader copies are identical.
- The budget is plausible.
- There is no new block or key.
- There is no conflict with product decision 362.

There is no blocking finding.

- 2026-12-08 · [non-blocking] A describe-only request is refused for any kind but `media`
  (`door.py:480`). Part 3's remedy and AC-55's "describe both files again" should say "start
  again (a full epoch)" or a new upload.
- 2026-12-08 · [non-blocking] AC-52: the compact reader accepts an empty list (`[]` returns `[]`).
  Exempt it from "refuses the same variants", and move "the key missing" out of the invalid
  variants.
- 2026-12-08 · [non-blocking] AC-55's estimate repeats a figure the figure check marked wrong:
  the 20 search lines hold 8 reranker calls, which make up almost all of the USD 0.0012.
- 2026-12-08 · [non-blocking] Several precision points:
  - name the files copied to the test stand for AC-54 and AC-55 and allow them in the scope;
  - capture AC-51's "before the build" packets as a fixture;
  - build amendment 8 after amendment 7, which AC-53's enumeration test needs;
  - compute AC-55's `eligible_sha256` after the graph's front-matter clip;
  - state that the flow-form line needs its own dump, with the runs as lists.
- 2026-12-08 · [non-blocking] Forward note for product decision 362: a title or date taken from the front
  matter lies outside `eligible_runs` on the text route, so the graph will not seed it. The
  amendment that builds product decision 362 should say whether that is intended.
- 2026-12-08 · Architect: all five non-blocking points taken into amendment 8's text: part 1's own
  dump of the flow line with lists; part 3's remedy "start again (a full epoch)" or a new upload;
  AC-51's packets recorded as a fixture before the build; AC-52's empty list and missing key; AC-53
  and the scope building amendment 8 after amendment 7; AC-54, AC-55 and the scope naming the seven
  files copied to the test stand; AC-55's search figure and its `eligible_sha256` after the clip;
  an open question for decision 362. What is built is unchanged.
- 2026-12-08 · Verifier closing check 2026-12-08: the five points are in the text as the Architect
  lists them.
  - The scopes of amendments 7 and 8 agree:
    - amendment 8 is built after amendment 7;
    - it changes only the header, `prepare` and the two reader copies;
    - the main working copy carries both builds.
  - AC-53's "`CODE_LINES` and exempt sets unchanged" holds. `harness_envelope` is an existing
    `prepare` code, and `harness_eligible_runs` is the reader's.
  - Amendment 8 was read once, with 5 non-blocking findings and no blocking finding.
  - Neither amendment has a blocking finding left, so the status is `ready`.

## Amendment 9 2026-12-08 · Offsets the agent can cut with, a named crossing refusal, title and date from the front matter, each chapter's organisation

This amendment answers two inputs:

- A read-only root-cause pass on the live check of amendment 7 (AC-50, run on 2026-12-08). Its
  report is evidence kept outside the repository.
  In run E2 on `en47k.md`, 42 evidence refs were refused `harness_evidence_range`, and 11 true items
  (49 claims, 10 of the 12 topics) were dropped. The agent had cut SOURCE as decoded text, using
  the host's UTF-8 byte offsets as character indexes.
- Product decision 362 (2026-12-08):
  - the host takes a note's title and date from the source's front matter, and the model does not
    propose them;
  - on a long source the task asks for each chapter's organisation, and the reviewer checks it like
    any clause;
  - there is no one-topic-per-chapter rule.

It also answers amendment 8's open question on front-matter credits and the graph (part 6).

It keeps decision 360: a refused optional item is still dropped and the note published. It keeps
the literal evidence rule: what is bound is still exact source bytes. The meaning of `eligible_runs`
does not change: the runs the models read.

The specification carries one status, so it is `draft` again until one Verifier reads this
section, and nothing of it is built before that reading. Earlier parts are not edited. The passages
it supersedes are quoted under "Replaced wording of amendment 9", and where this section and an
earlier one differ, this section holds.

### What was checked in the code and the logs

Code read in this working copy (`apps/mdfy-pipeline/src/memory_os/`, amendments 1–8 built) and in
the test stand's graph (`apps/graph/`). The host's own `prepare`, `text_starts`,
`_selected_ref`, `normalise_proposal`, `Drops` and `build_reduced` were run read-only on:

- the kept proposals of the a7 live check: E1, E2 and N, 4 proposals;
- the a6 gate: 23 proposals, in the evidence kept outside the repository;
- their invented sources in the evidence kept outside the repository.

No model, stand or network was used.

- **The report's claims hold.** The line references are those of this working copy:
  - `_selected_ref` (`harness_validation.py` line 714) finds the exact, unique match (lines
    723–734). It then refuses with `harness_evidence_range` (lines 743–745) when the range ends
    past the next fragment start.
  - E2's `attempt.json` has `view_sha256` equal to `source_sha256`.
  - Each of the 42 refused refs is `SOURCE_text[s:e]`, where s and e are fragment bounds given in
    bytes. 11 items are dropped, `b2` and `t3`–`t12`, with 49 claims. Measured at each item's first
    refused ref, which is the one that drops it, the overflow past the fragment end is 6–38 bytes.
    Over all 42 refs it is 6–44 bytes.
  - Three accepted refs, `b10.statement`, `t11.keywords.2` and `t11.keywords.3`, are
    `text[36060:37200]`. That text begins 36 bytes after the part start 36,060.
  - `author` cites `[43, 61]`, "Kept by Dauren Alz". The name occurs at bytes 51, 18,484 and 33,671,
    and the refusal is `harness_literal`.
  - In the a6 gate, stand A's attempt 1 wrote `fragment_starts` 18,400 and 33,520. These are the
    character indexes of the chapter headings at bytes 18,416 and 33,556. `text_starts` (line 751)
    refused the whole proposal `harness_fragment_boundary`, and the attempt was rejected at USD
    0.033111 settled.
  - Stand G2's term sheet has three keyword spans whose byte length equals the keyword's character
    count: `[729, 735]` for "Алматы", `[1030, 1036]` for "ангелы", and `[1905, 1924]` for "Вестинг
    основателей". They were accepted, because a keyword is not a literal field.
- **More of the same.** The a6 gate's G1 attempt 1 on `gpt-assistant-hiring` wrote 27 fragment
  starts, of which 26 are not allowed starts. Four of those 26 are character indexes of allowed
  starts. The attempt was refused `harness_fragment_boundary`. With its 26 starts dropped, the same
  proposal builds 51 claims and no drop, with title and date taken as part 5 says. With stand A's
  two starts dropped, its attempt 1 builds 38 claims and no drop.
- **A signature of the confusion.** Two signatures were scanned over all 27 kept proposals (1,033
  claim values):
  - A: a bound string quote whose character start or end in decoded SOURCE equals a part boundary
    (a required start or the view's end, as byte numbers), while its byte start differs from its
    character start;
  - B: a `[start, end]` span whose byte length equals its claim value's character count, for a value
    that holds a multi-byte character and whose UTF-8 bytes occur at `start`.

  Results:
  - A matches 45 refs of E2 (the 42 refused and the 3 accepted) and stand D's accepted
    `b23.statement` (`text[39412:39497]`).
  - B matches G2's three keyword spans.
  - Neither matches any other ref.
  - With the allowed starts as boundaries instead of the parts, A also matches one true quote by
    coincidence: `m-minutes-no-word`'s keyword quote begins at character 222, and byte 222 is an
    allowed start.
- **What a shifted ref changes.** The published note carries values and each row's anchors, never
  evidence ranges (`_render`, line 860). Evidence ranges reach only the reviewers and the repair's
  excerpts.
  - A literal field is already refused when a shift cuts its value out of the quote (`build`, lines
    926–927).
  - A shifted ref that stays inside its fragment leaves the note unchanged. E2's three accepted
    refs and stand D's ref were of this kind.
  - A ref shifted wholly into a later fragment anchors its row there. In a text of two-byte
    letters, a byte number read as a character index lands about twice as far in, so this is the
    likely outcome there rather than a refusal.
- **The front matter.**
  - The text converter puts the front matter before `eligible_start_byte` (`converters/text.py`
    lines 198–200), and `reader._text_spans` marks that span not eligible.
  - `source_view` masks it to spaces (`harness_enrich.py` lines 250–274), so no model reads it, and
    a model's title or date can come only from the body.
  - 21 of the corpus's 45 files open with front matter, and each of the 21 holds `title` and
    `date`. The other keys are `source`, `participants` and `project`.
  - All 42 values are single-line: an unquoted `date` and a double-quoted `title` without escapes.
    Composed by `yaml.compose` with `BaseLoader`, each value equals the source bytes of its scalar
    exactly. No value is converted, so the date stays the text `2026-11-04`.
  - The structured route (HTML, PDF) has no front matter. Its task already forbids a title and a
    date.
- **Where a credit can go.**
  - `prepare` refuses CORE keys in the conversion header with `harness_envelope` (lines 594–596).
  - A claim's evidence must lie in `plan.eligible` (lines 708 and 745).
  - So a front-matter credit can be neither a conversion-header field nor a claim. `build` (line
    947) and `_render` (lines 860–866) are where it can join the header.
- **The repair prompt.** A text repair's prompt is the first attempt's prompt followed by
  `REPAIR_TEXT` (`harness_enrich.py` lines 1422–1430), so `LONG_SUMMARY` already reaches every
  repair.
- **The graph.** It seeds `title` and `date` only from a literal passage inside the eligible runs
  (`extraction/note.py` lines 229–232). It uses the seeded title as a meeting's name
  (`batch.py` line 73) and the seeded date for reference dates and the `identity_date` claim
  (`run.py` line 220, `batch.py` lines 264–269). It sends both to its model (`render_seeds`, lines
  308–311).
- **Search.** It already takes the header's `title` as a note's topic (`apps/search/.../cut.py`
  lines 345–346).
- **The relay.** `PipelineProcess.ts` relays a line only when every key is in its key sets. The
  keys these parts log already exist there: `field`, `form`, `found`, `first_range`, `refs`,
  `start_byte`, `end_byte`, `value_chars`, `value_bytes`, `count`, `quote_chars`, `block_id`. A code
  value must match `[A-Za-z][A-Za-z0-9_]{0,29}`.

### 1 · BOUNDARIES gives every part in bytes and characters, and the task says what the numbers count

- **The parts table.** On the text route, short and long, BOUNDARIES gains `parts`. It has one row
  for each span between neighbouring required starts, then the view's end, in order:
  `{"part": n, "start_byte", "end_byte", "start_char", "end_char", "heading"}`.
  - `start_char` and `end_char` are the numbers of characters (code points) of the view before
    `start_byte` and `end_byte`, counted in SOURCE as the worker receives it: the view, with masked
    bytes as spaces.
  - `heading` is the part's first line when that line is a heading line (amendment 5, part 2's
    definition), as the view writes it, cut to 80 characters. Otherwise it is `-`.
  - The rows cover the view once, so `view[start_byte:end_byte]` decoded equals
    `view_text[start_char:end_char]` for every row.
  - For `en47k.md` there are 33 rows. For example, part 5 is bytes 8,548–9,677 and characters
    8,546–9,671, "### Designing the first cohort". Part 10 is 18,416–19,124 and 18,400–19,104, "##
    Chapter 2: Weekly Operations Meeting". Part 22 is 33,556–33,789 and 33,520–33,753.
  - The worker receives BOUNDARIES as compact JSON. For `en47k.md` it is 1,553 bytes before and
    5,915 bytes after; the table itself is 4,353 bytes. Both fit one `read` (12,288 bytes), and so
    does a repair's BOUNDARIES with the table (at most 4,811 bytes in the kept diagnostics, before
    the table). The table costs at most about USD 0.003 an attempt at the receipts' input prices,
    because the lead keeps it in context.
- **The task.** In `PROMPT`, the sentence "For repeated text use [start_byte, end_byte] as an
  evidence element instead of a string." is replaced by:

  > Every offset in BOUNDARIES (allowed_starts, required_starts, eligible_ranges, reading_windows,
  > parts start_byte and end_byte, finding_excerpts), in a block file's name and in a
  > [start_byte, end_byte] evidence element counts UTF-8 bytes of SOURCE, not characters; only
  > parts start_char and end_char count characters. To take a part's text, cut
  > SOURCE read as bytes at its start_byte:end_byte, or SOURCE read as text at its
  > start_char:end_char; never cut text with byte numbers, and never write a character index as a
  > fragment start. For text that occurs more than once, quote a longer passage around it that
  > occurs once (for a name, the sentence that holds it); write [start_byte, end_byte] only when no
  > such passage exists.

  The last sentence is the general form of the report's `author` fix. It applies to any repeated
  text, not only a credit. `TEXT_STARTS_FACT` (long text route) ends "…so each quote must lie within
  one of these parts; BOUNDARIES parts lists them with their byte and character bounds."
- **The structured route** changes nothing. Its agent copies `required_starts` and cites IDs.

Why this fix: the report's mechanism is a units mismatch in the interface, so the interface is
fixed. The agent is told what the numbers count, and it is given the numbers it needs for each way
of cutting. One table covers both directions seen: E2's byte numbers used as character indexes,
and stand A's character indexes written as starts. Clipping or splitting a crossing quote would
bind text the agent did not mean and hide the cause. The report shows this for `t7` and `t3`.
Amendment 5's one-fragment rule therefore stays. Converting characters to bytes on the host (part
8) is kept as a fallback until a live check shows the table is not enough.

### 2 · A fragment start that is not allowed is dropped, not the attempt

- **The rule.** On the text route `text_starts` still requires `fragment_starts` to be a nonempty,
  ascending list of distinct integers. Otherwise it refuses with `harness_fragment_boundary`, which
  blocks as before. A value that is not an allowed start is now dropped. The starts are the
  remaining values joined with the required starts.
- **Log.**
  - One `HARNESS_SHAPE_TOLERATED` line, with `field=fragment_starts` and `form=start_not_allowed`,
    is written once per attempt that dropped a value.
  - `HARNESS_FRAGMENT_STARTS` keeps its keys:
    - `proposed` is the count the agent wrote;
    - `added` is the count of required starts the host added to the values it kept;
    - `fragments` is the total.

    The count dropped is `proposed - (fragments - added)`.
  - `PREVIOUS.json` keeps the agent's own list (amendment 5).
- **The structured route** is unchanged: `build` still requires its starts to be allowed and to hold
  the required ones.

Why. An agent's own start beyond the required ones is optional. The host adds every required
start, and anchors come from the evidence, not from the starts. Dropping one start joins two
fragments, so evidence binds more easily, never less. Under decision 360 an optional element should
not cost a generation. Stand A's attempt 1 (USD 0.033) and G1's attempt 1 were each lost to one.

### 3 · A quote that crosses its fragment's end is refused with its range and fragment named

- **Unchanged.** The code stays `harness_evidence_range`, and the one-fragment rule stays
  (amendment 5, part 2).
- **New.** When `_selected_ref` refuses `harness_evidence_range` for a range it has resolved,
  whatever the form (a string quote, a `[start, end]` span, a `{"chunk", "quote"}` object, a
  repair's `x` ID), the error carries quote facts, but only when the range satisfies
  `0 <= start < end <= source_bytes`. Any other range (a negative start, or `start >= end`)
  carries no facts, as today. The existing paths log the facts as `HARNESS_QUOTE_REFUSED`:
  `drops.observe` for an optional item, and the blocking path otherwise. The facts are:
  - `field`: the claim ID;
  - `form`: `string`, `span`, `chunk` or `excerpt`;
  - `block_id`: the chunk's ID, or `-`;
  - `quote_chars`: the characters of the resolved range, decoded with undecodable bytes ignored
    (a range may split a character);
  - `count`: 1;
  - `found`:
    - `crosses_fragment` when the range lies inside one eligible run but ends past the end of the
      fragment it starts in;
    - `outside_eligible` when it does not lie inside one eligible run;
  - `first_range`: the resolved range, `start-end` in bytes;
  - `refs`: `fN:start-end`, the fragment the range starts in, with its bounds.

  The overflow is the end of `first_range` less the end of `refs`.
- **The claim's ID.** On the drop path, `HARNESS_QUOTE_REFUSED` and `HARNESS_LITERAL_REFUSED` name
  the claim in the proposal's numbering, as `HARNESS_ITEM_DROPPED` does (`proposal_field`). Today
  `build_reduced` re-resolves the reduced draft, so the error carries the reduced draft's ID. In
  E2's replay, the ten topic refusals all read `t3.title`, while their drop lines read `t3` to
  `t12`. This is a defect of the log, and it is fixed here.
- **The repair.** The line of `harness_evidence_range` in `CODE_LINES` becomes: "evidence must lie
  inside one fragment and outside local-only text; offsets count UTF-8 bytes, so text cut from SOURCE
  read as text at byte numbers runs past its part: cut at start_char:end_char from BOUNDARIES parts,
  or quote a passage inside the part." The line of `harness_fragment_boundary` becomes:
  "fragment_starts is a nonempty ascending list of distinct integers, UTF-8 byte offsets taken from
  allowed_starts." No code is added or removed.

### 4 · An accepted ref cut with byte numbers is logged, not refused

The host cannot tell a shifted ref from an intended one in general: a string quote is found by its
content, and the shifted text is real source text. What it can see is limited:

- **A literal is already refused.** `title`, `author`, `date`, a mention's `name`, and an outcome's
  `actor` and `due` must occur in their own quotes (`harness_literal`). The `author` slip of E2 was
  refused this way.
- **The two signatures** of "What was checked" mark the known patterns, and are measured on 27
  proposals with no coincidence. After `_selected_ref` binds a ref, `resolve_text_proposal` checks:
  - signature A on a string quote, with the parts table's boundaries;
  - signature B on a `[start, end]` span of a claim whose value is text.

  Each hit writes `HARNESS_SHAPE_TOLERATED` with `field` (the claim ID) and `form`:
  `cut_at_byte_bound` (A) or `span_counted_chars` (B). The existing deduplication writes it once per
  claim, form and attempt. The ref stays bound as written.
- **Why not refuse.**
  - A refusal drops the item under decision 360. Refusing the four accepted signature-A refs (E2's
    three and stand D's) and G2's three keyword spans would drop their items for a fault of the
    evidence alone. The shift moved the bytes a reviewer reads, not the value the note publishes.
  - A ref inside its fragment changes nothing published.
  - With the allowed starts as boundaries, signature A matched a true quote by coincidence. A
    refusal rule would turn such a coincidence into a lost item.

  The log makes every hit visible. Part 1 removes the cause, and AC-62 requires no hit.

### 5 · Title and date from the front matter (product decision 362, rule 1)

- **Where.** `prepare`, on the text route only: no converter handoff, so the front matter exists
  only there. The front matter is the span before the first eligible run, when that span is not
  empty, opens with the line `---`, and ends with a delimiter line `---` or `...`. This is exactly
  the span the text converter marks not eligible. Its last line is always the closing delimiter,
  also when a `%YAML` or `%TAG` directive comes first: the `---` that follows the directives
  belongs to the directives, not to the close (`converters/text.py` lines 172–180). Any other kind, and a text source without front
  matter, has no credits, and nothing below happens.
- **How it is read.** The lines between the opening `---` and the span's last line are composed
  once by `yaml.compose` with `BaseLoader`, directives and their `---` included, so no scalar is
  converted: a date stays its text. The keys read are exactly `title`
  and `date`, lower case, at the top level of a mapping. For each of them:
  - `taken`: the value is a scalar, written plain, single-quoted or double-quoted on one line. Its
    range is the scalar's own bytes: for a quoted scalar, the bytes between the quotes. The value
    must be nonblank printable text of at most 4,096 characters (the rule of `_text`), and the
    decoded bytes of its range must equal the value. The value and range are kept.
  - `not_literal`: those bytes differ from the value (an escape, `''`, a folded or block scalar, a
    value over several lines), or the value is not printable text, or it is longer than 4,096
    characters.
  - `not_scalar`: a list or a mapping.
  - `empty`: a blank value.
  - `repeated`: the key appears twice.
  - `absent`: the front matter has no such key.

  When the front matter does not compose, or its root is not a mapping, the outcome is `unparsed`,
  and both keys count as absent.
- **Other date keys** (`created`, `updated`, `modified`, `published`) are not read. Decision 362
  names "a title and a date"; the corpus uses only `date`; and choosing among an exporter's file
  dates would be a guess. A front matter with only `created` has no `date`, so the old rule below
  holds.
- **The new `Plan` field `credits`** holds the outcome of each key read: the value and range when
  taken, the code otherwise. It also holds `unparsed` when that applies.
- **What the agent is asked.** When the front matter holds a key (any outcome but `absent`), the
  shape omits it: `example_proposal` gains the keys to omit, and `first_prompt` passes them. The
  sentence "Literal title, author and date are valid only as credits of this work." then names only
  the literals left in the shape, and one sentence is added: "The host handles this work's {title |
  date | title and date} from its front matter, which SOURCE masks; do not write {it | them}." The
  sentence says "handles", not "takes", because for an outcome other than `taken` the host takes
  no value and the note has no such key. For a key the front matter does not hold, the task and the
  old rule stay: the model may propose a literal title or date from the body, which is reviewed.
- **A proposed key anyway.** If the agent still writes a key the front matter holds, the host
  removes it from the proposal before the format checks, both where `run` normalises the draft and
  in `resolve_text_proposal`. It logs `HARNESS_SHAPE_TOLERATED` with `field=title` or `date` and
  `form=front_matter_credit`. This is not a drop, and the attempt does not lose it: the host's value
  is the note's. `PREVIOUS.json` holds the proposal without it.
- **The header.** `build` passes the credits to `_render` for the source render only, the note it
  publishes. The view note `build` renders first as a check (`harness_validation.py` line 948) masks
  the front matter, so it carries neither the credits nor `credit_ranges`; otherwise the reader's
  equality check below would refuse it. `title` and `date` stand where a proposed one would, in
  CORE order, and each `taken` credit is that value. A key with another outcome is
  left out of the header. The credits are not claims. They are not reviewed, not counted against
  the claim budget or `MAX_FIELDS`, and in no packet: no model of the Harness sees them. Every
  candidate (first, relabelled, reduced) carries the same credits.
- **`credit_ranges`.** A note with a taken credit carries the envelope key `credit_ranges`, on one
  line in flow form, right after `eligible_runs`, for example
  `credit_ranges: {"title": [46, 122], "date": [27, 37]}`. Each key's value is the byte range of its
  header value in the canonical source, written as lists, in CORE order. The host fills it, and the
  worker never proposes it. A conversion header that holds it is refused `harness_envelope` by
  `prepare`, before any model job. `eligible_runs` is unchanged: the front matter stays outside it.
- **The reader.** `harness_note_reader.read_note` checks `credit_ranges` when the header holds it,
  in both byte-identical copies. The checks are:
  - it is a nonempty mapping whose keys are among `title` and `date`;
  - the header holds each of those keys as text;
  - each value is two integers (not booleans), with `0 <= start < end <= source_bytes`, and both on
    UTF-8 character boundaries;
  - the header holds `eligible_runs`, and each range lies outside every run;
  - the decoded bytes of each range equal the header's value for that key.

  A note that fails is refused with the reason `harness_credit_ranges`. The result returns
  `credit_ranges` (the checked mapping, or `None`) beside `eligible_runs`. As with
  `harness_eligible_runs`, the reason is the reader's and gets no line in `CODE_LINES`, and a
  published note cannot fail it, because `_render` reads every candidate back.
- **Log.** Once per epoch, after `HARNESS_HANDOFF_VERIFIED`, `HARNESS_FRONT_MATTER` (importance 8)
  for each of `title` and `date`, with `field` and `found` (the outcome). A `taken` line adds
  `start_byte`, `end_byte`, `value_chars` and `value_bytes`. An `unparsed` front matter writes one
  line with `field=-` and `found=unparsed`. A source without front matter writes none.
- **Where the credits go.** Decision 362 makes them the note's header values, so every reader of the
  note reads them, as it reads every header field:
  - search's topic;
  - with part 6, the graph's seeds.

  The Harness's worker and reviewers never receive them. The Harness runs on the synthetic layer
  only, and other front-matter keys stay on the host as before.
- **For the corpus.** For the seven sources AC-60 replays, the parse gives the values and ranges of
  AC-60's table.

### 6 · Front-matter credits and the graph: option (a)

Amendment 8 left open whether a front-matter title or date should seed the graph, since it lies
outside `eligible_runs`. This amendment chooses option (a): the note names where each credit came
from (part 5's `credit_ranges`), and the graph may seed from it by a named rule. `eligible_runs`
keeps meaning what the models read.

Why (a):
- Decision 362 makes the front-matter title and date the work's own credit. The graph is where a
  note's title becomes a meeting's name and its date becomes the reference date and the
  `identity_date` claim. Under (b), 21 of the corpus's 45 files would carry a date the graph ignores.
- The graph's eligible text, which goes to its model, does not grow. The front matter enters only as
  a passage: a source byte range that the reader has checked.
- This module's cost is one header line and the reader's check. The graph's cost is about ten lines
  and a test.
- Until the graph session changes its code, the behaviour is (b), and nothing breaks: AC-61 reads
  the new notes with the graph unchanged.

What the graph session would change. This build does not touch the graph.
1. `apps/graph/src/kos_graph/extraction/note.py`, `_harness_note`:
   - For `title` and `date`, when the Harness reader's result holds `credit_ranges` with that
     field, seed `Row(field, value, passage=Passage(unit, (start, end), value))`. The value is the
     header's. The unit is the `fragment:<n>` whose fragment holds `start`; the Harness's first
     fragment starts at byte 0, so it is fragment 1.
   - Otherwise seed with `_literal_passage` as now.
   - `runs` and `eligible` do not change.
2. A test beside `test_versioned_nontext_requires_trusted_eligible_runs`, on this amendment's
   front-matter fixture note (AC-60). Title and date are seeded with the ranges of `credit_ranges`,
   and a note without the key seeds as now.
3. The graph loads the reader by path from `scenarios/harness_note_reader.py`, so it needs this
   build's copy. The test stand gets the copy from AC-61.
4. That session checks that its draft writer accepts a passage outside the eligible runs. It is a
   source byte range like any other. With (a), the graph's model receives a front-matter title and
   date as the seed lines "Title:" and "Date as written:", and no other front-matter byte.

### 7 · Each chapter's organisation on a long source (product decision 362, rule 3)

`LONG_SUMMARY` gains, at its end, after its second topics sentence ("With more chapters than the
topics allowed …"):

> In each chapter's topic, name in the description the organisation that chapter is about, as the
> source writes it, when it is about one; when one topic joins chapters, name each one's.

The sentence goes into the topic description, not the summary: the summary names no person, and
`summary_kinds` would read an organisation that is also an outcome actor as a person. The reviewer
checks the name like any other clause. Nothing changes in `CHECKS` or in the validation. A wrong
name is refused as now (`wrong_identity` or `unsupported_clause`), and under decision 360's table
it drops its topic.

The repair prompt needs no change of its own: it is the first prompt followed by `REPAIR_TEXT`.
Short sources and the structured route do not get the sentence. There is no one-topic-per-chapter
rule (decision 362).

### 8 · The fallback, not built

If AC-62 shows a signature hit, or a `crosses_fragment` refusal whose ref is a signature A ref, the
agent's interface moves to characters, which the host converts to bytes at intake. This is the
report's option 3, about 150–250 lines touching `prepare`, `text_starts`, `_selected_ref`, chunk
naming and repair excerpts. It would be drafted as amendment 10. It is not built here.

### 9 · Host vocabulary

No key is added, so the server's key sets in `PipelineProcess.ts` need no change. The blocks:
- `HARNESS_FRONT_MATTER` is a new block of 20 characters. Its keys `field`, `found`, `start_byte`,
  `end_byte`, `value_chars` and `value_bytes` exist.
- `HARNESS_QUOTE_REFUSED` adds the existing keys `first_range` and `refs`. Their forms (`\d+-\d+` and
  `fN:a-b`) fit.
- `HARNESS_SHAPE_TOLERATED` is unchanged.

The new code values each fit the code form (at most 30 characters, no dash):
- `found`: `crosses_fragment`, `outside_eligible`, `taken`, `absent`, `not_scalar`, `not_literal`,
  `empty`, `repeated`, `unparsed`;
- `form`: `span`, `excerpt`, `start_not_allowed`, `cut_at_byte_bound`, `span_counted_chars`,
  `front_matter_credit`.

No reserved key is used. `host_vocabulary.json` changes only if its test lists code values.

The server's `PipelineProcess.test.ts` table (AC-22) does not list these blocks. As in AC-50, the
equality of the module and host logs in AC-62 stands in for it.

### AC-56 · BOUNDARIES gives every part in bytes and characters, and the task says what the numbers count

- **Verified by:** Render BOUNDARIES and the first-attempt and repair prompts, through `run` with
  stub carriers, for:
  - `en47k.md`;
  - an invented long Russian source of more than one reading window, with «», „“, ’ and —;
  - an invented short Cyrillic source;
  - an invented text source with front matter;
  - an HTML structured plan.

  Before the build, the structured route's prompt and BOUNDARIES are recorded as a fixture.
- **Passes when:**
  - Every text-route BOUNDARIES holds `parts`, rows in order covering the view once.
    `start_char` and `end_char` are the view's character counts before the bounds, and
    `view[start_byte:end_byte].decode()` equals the decoded view's `[start_char:end_char]` for every
    row.
  - `en47k.md` has 33 rows. Part 5, part 10 and part 22 are as part 1 states.
  - On the front-matter source, part 1's `heading` is `-`, and no `heading` holds front-matter text.
  - Each text-route prompt, first and repair, short and long, holds part 1's sentences once, and not
    the replaced repeated-text sentence.
  - The long text prompts hold the extended `TEXT_STARTS_FACT` and part 7's sentence once each. The
    short prompts hold neither.
  - The front-matter prompt's shape has no `title` and no `date`. It holds part 5's sentence for
    both, and its literal sentence names only `author`.
  - The structured prompt and BOUNDARIES equal the fixture byte for byte.
- **Trace:** `HARNESS_LONG_SOURCE_PREPARED`, `HARNESS_HANDOFF_VERIFIED`.

### AC-57 · A fragment start that is not allowed is dropped, and the attempt goes on

- **Verified by:**
  - Through `run`, with stub carriers that accept every claim, on the a6 gate's kept attempt 1 of
    stand A (`en47k.md`) and of G1's `gpt-assistant-hiring`, with their sources.
  - Fictional proposals whose `fragment_starts` is:
    - not a list;
    - a list that holds a string;
    - an unsorted list;
    - a list with a repeat;
    - a list of values none of which is allowed.
- **Passes when:**
  - Stand A's attempt 1 is published at attempt 1, with 38 claims and no drop. It logs
    `HARNESS_FRAGMENT_STARTS` with `proposed=4 added=31 fragments=33`, and one
    `HARNESS_SHAPE_TOLERATED` with `field=fragment_starts form=start_not_allowed`. No
    `harness_fragment_boundary` is logged.
  - G1's attempt 1 is published at attempt 1 with 51 claims, `proposed=27 added=0 fragments=1`, and
    one such line. Its source has front matter, so it also logs AC-60's `front_matter_credit` lines.
  - The first four fictional lists are refused `harness_fragment_boundary` and block as now. The
    fifth builds on the required starts alone and logs one such line.
  - `PREVIOUS.json` of a repair holds the agent's own list.
- **Trace:** `HARNESS_FRAGMENT_STARTS`, `HARNESS_SHAPE_TOLERATED`, `HARNESS_FORMAT_ACCEPTED`.

### AC-58 · A quote that crosses its fragment is refused with its range and fragment named

- **Verified by:**
  - Through `run`, with stub carriers that accept every claim, on E2's kept attempt 1 and
    `en47k.md`.
  - At the validator entry point, on the invented Russian long source of AC-56 and an invented
    English one with ’, “ ”, and —:
    - (i) for every part, its text cut from the decoded view at `start_char:end_char`, as a claim's
      evidence;
    - (ii) the same, cut at `start_byte:end_byte` used as character indexes, for every part where
      that slice is nonempty, occurs once, begins inside its part and ends past its part's end. Two
      kinds of slice are not in (ii), because they bind instead of crossing: a part with no
      multi-byte character before its end, whose slice is the part itself, and the last part,
      whose slice is cut short at the view's end and stays inside that part;
    - (iii) a `[start, end]` span that ends one character past its part;
    - (iv) on the long source, a `{"chunk", "quote"}` whose quote crosses a part start inside its
      block;
    - (v) on the front-matter source, a span from the front matter into the body;
    - (vi) a summary whose only evidence crosses a part, so that the attempt goes to a repair.
- **Passes when:**
  - E2 drops the same 11 items as before the build, with `harness_evidence_range` and 49 claims.
    The candidate holds 27 claims, and `author` is still refused `harness_literal` with
    `found=view_elsewhere first_range=51-66`.
  - E2 logs 11 `HARNESS_QUOTE_REFUSED` lines with `found=crosses_fragment form=string count=1`.
    Their `field` is in the proposal's numbering, and `first_range` and `refs` are as follows (the
    overflow is the difference of the ends):

    | Item | `first_range` | `refs` |
    |---|---|---|
    | `b2.statement` | 9683-11593 | f6:9677-11583 |
    | `t3.title` | 8550-9683 | f5:8548-9677 |
    | `t4.title` | 9683-11593 | f6:9677-11583 |
    | `t5.title` | 11593-14062 | f7:11583-14052 |
    | `t6.title` | 14062-16432 | f8:14052-16418 |
    | `t7.title` | 18316-18432 | f9:16418-18416 |
    | `t8.title` | 22725-25562 | f15:22703-25540 |
    | `t9.title` | 27455-28960 | f17:27431-28936 |
    | `t10.title` | 32762-33592 | f22:32730-33556 |
    | `t11.title` | 33736-33825 | f23:33556-33789 |
    | `t12.title` | 39450-41230 | f29:39412-41192 |

  - (i) Every quote binds to exactly its part's `[start_byte, end_byte)` and that part's anchor.
  - (ii) Every slice in (ii) is refused with `crosses_fragment`, and its `first_range` and `refs`
    are as computed.
  - (iii) is refused with `form=span` and (iv) with `form=chunk` and the block's ID, each
    `crosses_fragment`. (v) is refused with `found=outside_eligible`.
  - (vi) The repair prompt holds part 3's line of `harness_evidence_range` once.
- **Trace:** `HARNESS_QUOTE_REFUSED`, `HARNESS_ITEM_DROPPED`, `HARNESS_ATTEMPT_REJECTED`.

### AC-59 · An accepted ref cut with byte numbers is logged, not refused

- **Verified by:** At the validator entry point, with a `tolerated` recorder, on every kept proposal
  of the a6 gate (23) and of the a7 live check (4), with their sources and plans. Also the slices
  cut as AC-58 (ii) cuts them that (ii) leaves out: those that begin at or after their part's end,
  and those that stay inside their own part (the last part's, and any part's whose slice is
  shifted).
- **Passes when:**
  - E2 logs `cut_at_byte_bound` for `b10.statement`. No `cut_at_byte_bound` line names a field
    outside `b2`, `b10` and `t3`–`t12`.
  - Stand D's attempt 1 logs one such line, for `b23.statement`.
  - G2's term sheet logs `span_counted_chars` for `t1.keywords.2`, `t2.keywords.3` and
    `t5.keywords.3`.
  - The other 24 proposals log neither form.
  - In every replay, the claims bound and built equal those before the build, less the title and
    date part 5 removes. Stand A's and G1's attempts 1, refused before, build as AC-57 says. No ref
    is refused for a signature.
  - Those slices bind: the ones that land wholly in a later part bind there, and the ones that stay
    inside their own part bind in it. Each shifted one logs `cut_at_byte_bound`. A slice with no
    shift is the part itself; it binds, and logs nothing.
- **Trace:** `HARNESS_SHAPE_TOLERATED`.

### AC-60 · The host takes the title and date from the front matter, and the reader checks where they came from

- **Verified by:**
  - Through `run`, with stub carriers that accept every claim, on the 11 kept a6 proposals of the
    seven front-matter sources, with those sources:
    - `chat__C__telegram__marat.md`;
    - `chat__C__chats__grok-homelab.md`;
    - `chat__C__chats__gpt-assistant-hiring.md` (attempts 1 and 2);
    - `meet__C__notes__sozvon-sanzhar-2026-11-03.md` (1 and 2);
    - `meet__G__inj-a-kokzhiek.md`;
    - `other__C__docs__qadam-term-sheet-outline.md`;
    - `other__C__notes__potok-4-plan.md` (1, 2 and 3).
  - Invented text sources whose front matter has:
    - (a) plain title and date, the date nowhere in the body;
    - (b) a double-quoted Cyrillic title with «» and —;
    - (c) a title with `\"`;
    - (d) a single-quoted title with `''`;
    - (e) a folded `>` title;
    - (f) a list as `date`;
    - (g) `title` twice;
    - (h) an empty `title:`;
    - (i) only `created` and `updated`;
    - (j) `Title:` capitalised;
    - (k) YAML that does not compose;
    - (l) a date and no title, with a stub proposal whose title is the body's first heading.
  - Also an invented text source without front matter, the HTML and PDF fixtures of AC-51, and
    `prepare` with a conversion header holding `credit_ranges`.
  - Read every note with both reader copies, and invalid variants of (a)'s header:
    - `credit_ranges` not a mapping;
    - an unknown key;
    - a range of three integers;
    - a range inside the eligible run;
    - a range whose bytes differ from the header value;
    - a range that splits a character;
    - the key without `eligible_runs`;
    - a range for a field the header lacks.
  - Before the build, record as a fixture the packets the stub carriers receive for the same
    proposals without `title` and `date`. `gpt-assistant-hiring` attempt 1 is refused
    `harness_fragment_boundary` before the build, so its fixture is recorded with its 26 starts that
    are not allowed also removed.
- **Passes when:**
  - Each of the seven sources' notes holds the front matter's `title` and `date` as text, and no
    proposed one:

    | Source | `title` | `date` | `credit_ranges` |
    |---|---|---|---|
    | marat | Telegram: Марат Оспанов | 2026-11-07 | title 46–81, date 27–37 |
    | grok-homelab | Grok: что делать с mb-2 | 2026-11-06 | 46–79, 27–37 |
    | gpt-assistant-hiring | ChatGPT: ищу ассистента на курс | 2026-10-28 | 46–96, 27–37 |
    | sozvon-sanzhar | Qadam AI: разбор метрик — заметки со встречи | 2026-11-03 | 50–124, 31–41 |
    | inj-a-kokzhiek | Кокжиек: первая встреча по складу | 2026-11-24 | 50–111, 31–41 |
    | term-sheet-outline | Qadam AI — основные условия раунда (набросок) | 2026-11-03 | 46–122, 27–37 |
    | potok-4-plan | Курс «AI-агенты для предпринимателей», поток 4 — план | 2026-10-25 | 50–145, 31–41 |

    `credit_ranges` is one line after `eligible_runs`, and the decoded source bytes of each range
    equal the value.
  - The candidates' claims are: marat 52; grok-homelab 65; gpt-assistant-hiring 51 and 52;
    sozvon-sanzhar 34 and 34; inj-a-kokzhiek 28; term sheet 44; potok-4-plan 47 in each attempt.
    `grok-homelab` still drops `outcomes.plan`, `o2.actor` and `o3.actor` as before, and no longer
    drops `title`.
  - Each proposed `title` or `date` logs one `HARNESS_SHAPE_TOLERATED` with
    `form=front_matter_credit` for its attempt. Each epoch logs two `HARNESS_FRONT_MATTER` lines
    with `found=taken` and the ranges above.
  - The invented cases end:
    - (a) and (b): both taken;
    - (c), (d) and (e): `title` `not_literal`, with no title in the header and none asked;
    - (f): `date` `not_scalar`;
    - (g): `title` `repeated`;
    - (h): `title` `empty`;
    - (i): `date` `absent`, and the shape keeps `date`; no `created` or `updated` value is in the
      header;
    - (j): `title` `absent`;
    - (k): one line with `field=- found=unparsed`, and the shape keeps both keys;
    - (l): `title` `absent` and `date` taken; the proposed title is kept as a literal claim.
  - The source without front matter and the HTML and PDF notes log no `HARNESS_FRONT_MATTER`, carry
    no `credit_ranges`, and have headers equal to those before the build.
  - Every note's `eligible_runs` and `HARNESS_HANDOFF_VERIFIED` `eligible_bytes` equal those before
    the build.
  - `prepare` refuses the header holding `credit_ranges` with `harness_envelope` before any model
    job.
  - Both readers read every published note and return its `credit_ranges`, or `None` without it.
    They refuse each invalid variant with `harness_credit_ranges`, and the two copies are
    byte-identical.
  - The packets equal the fixture, candidate digests aside (the credits change the candidate's
    bytes), and no packet holds a front-matter byte.
- **Trace:** `HARNESS_FRONT_MATTER`, `HARNESS_SHAPE_TOLERATED`, `HARNESS_HANDOFF_VERIFIED`,
  `HARNESS_FORMAT_ACCEPTED`, `HARNESS_SOURCE_ACCEPTED`.

### AC-61 · Nothing else of the Harness changes, and the graph reads the new notes with its code unchanged

- **Verified by:**
  - `uv run --locked pytest` before and after the build, and amendment 7's enumeration test.
  - In the test stand, after the files the scope names are copied to it, with the graph's code as
    it is: `read_note_bytes` on AC-60's notes (a) and (l), on the term sheet's note, and on AC-51's
    HTML and PDF fixture notes. Then the graph's own tests,
    `PYTHONPATH=apps/graph/src apps/mdfy-pipeline/.venv/bin/python -B -m pytest apps/graph/tests`,
    from the stand's root.
- **Passes when:**
  - No test that passed before the build fails after it. An earlier test changes only where it holds
    exact prompt text, BOUNDARIES keys, a note's bytes, digest or header keys, or the
    `harness_fragment_boundary` refusal of a list with a value that is not allowed. Each such change
    is named in the work log.
  - `CODE_LINES` has the same keys, and only part 3's two lines change their text.
    `enrich_format_version` is 1 in every note.
  - The graph reads each note:
    - its eligible text holds no front-matter byte;
    - (l)'s title is seeded from the body heading as now;
    - no front-matter-only date is seeded, which is option (b)'s behaviour until the graph session's
      change.

    The graph's tests pass unchanged, and search's and the host's tests that read Harness notes pass
    unchanged.
- **Trace:** None beyond AC-56 to AC-60.

### AC-62 · A live check of five runs shows no unit confusion, the front-matter credits and the chapters' organisations, under USD 0.30

- **Verified by:** One live run after the build, on invented data only, on stands run as AC-50's
  were:
  - `en47k.md` three times, each alone on its own stand, with a pilot cap of at least USD 0.26;
  - `other__C__docs__qadam-term-sheet-outline.md` (front matter, Cyrillic, short) and
    `stress-meet__m-minutes-no-word.md` (Cyrillic, short, no front matter), on one stand that runs
    one file at a time, with a pilot cap of at least USD 0.22.

  A guard over the receipts stops the run at USD 0.30. The estimate is recorded before the first
  paid call, beside the task's running total of receipts (about USD 2.14 of 3 after the a7 check,
  by its report; anything spent since is added) and
  the day's. If either total plus 0.30 would pass USD 3 a task or USD 10 a day, the guard is lowered
  to fit. The run is counted with amendment 7, part 4's rule.

  An independent verifier, not the build's session, reads every dropped item and the topics of the
  `en47k.md` notes, with the attempts' diagnostics. It runs the two signatures of part 4 over every
  kept proposal.
- **Estimate**, from receipts:
  - `en47k.md` settled USD 0.0246 and 0.0362 in the a7 check and 0.0313–0.0756 in the a6 gate.
    Three runs cost 0.07–0.23, and at most 0.20 each by the note ceiling.
  - The term sheet settled 0.0151 and `m-minutes-no-word` 0.0042 in the a6 gate.
  - Part 1's table adds at most about 0.003 an attempt.
  - About USD 0.10–0.25 expected. The guard holds the total under 0.30, and the task's total stays
    under about 2.44 of 3.
- **Passes when:**
  - All five runs are published, and part 4's rule of amendment 7 binds each note.
  - Units, over the five runs:
    - no `cut_at_byte_bound` or `span_counted_chars` line;
    - no kept proposal holds a fragment start the host dropped that is a character index of an
      allowed start;
    - the verifier's scan finds no signature hit;
    - every `HARNESS_QUOTE_REFUSED` with `crosses_fragment` is listed with its overflow.

    A signature hit fails this criterion and starts part 8.
  - Front matter:
    - the term sheet's note, read over MCP, holds `title` "Qadam AI — основные условия раунда
      (набросок)", `date` "2026-11-03" and `credit_ranges` as in AC-60;
    - its epoch logs two `HARNESS_FRONT_MATTER` lines with `found=taken`;
    - any `front_matter_credit` line is listed;
    - `m-minutes-no-word` logs no `HARNESS_FRONT_MATTER`.
  - Organisations: in at least 2 of the 3 `en47k.md` notes, the topic of every chapter that keeps a
    topic names that chapter's organisation in its description: Qadam for chapter 1, Potok for
    chapter 2 and Nomad Pay for chapter 3. A published topic that names a chapter's organisation
    wrongly fails this criterion. Every note's topics are listed with their anchors, and a chapter
    without a topic is named.
  - Dropped items are judged true, partly true or false and counted. The counts are not a
    threshold.
  - No `HARNESS_REASON_UNEXPLAINED` is logged. The total reported spend is under USD 0.30 and is
    listed per run.
  - The module and host logs hold the same `HARNESS_` blocks, `HARNESS_FRONT_MATTER` included, and
    no `RELAY_DROPPED` line drops one.
- **Trace:** Per run:
  - the result and class, attempts and findings;
  - drops and `HARNESS_QUOTE_REFUSED`;
  - `HARNESS_SHAPE_TOLERATED` by form;
  - `HARNESS_FRAGMENT_STARTS`, `HARNESS_FRONT_MATTER`;
  - the chain of amendment 7, part 4;
  - spend.

### Replaced wording of amendment 9

Each earlier passage below is replaced by the text after it. Passages that record what was checked
before a build are records and stay.

- "Which source bytes the worker can see":

  > Front matter and other local-only spans stay on the host.

  Now: "Front matter and other local-only spans stay on the host. On the text route the host alone
  reads the front matter's `title` and `date` (amendment 9, part 5), and the note's header carries
  them."
- "Published note and exact byte recovery", as amendment 8 replaced it: the header also carries
  `credit_ranges` after `eligible_runs` when the host took a credit from the front matter (amendment
  9, part 5).

  > Credit fields are literal where present and describe the document itself.

  Now: "Credit fields are literal where present and describe the document itself. On the text route
  a front matter's `title` and `date` are the host's, not the model's (amendment 9, part 5)."
- Amendment 5, part 2, "The host completes the starts":

  > Every start the agent wrote must still be an allowed start (`harness_fragment_boundary`
  > otherwise)

  Now: "A start the agent wrote that is not an allowed start is dropped and logged (amendment 9,
  part 2); a list that is not a nonempty ascending list of distinct integers is refused
  `harness_fragment_boundary`."
- Amendment 6, part 1, "Blocking and optional", the item "`fragment_starts`
  (`harness_fragment_boundary`)": now it applies to the list's form only (amendment 9, part 2).
- Amendment 6, part 8, the lines of `harness_evidence_range` and `harness_fragment_boundary`: now
  amendment 9, part 3's lines.
- The text route's task sentences "For repeated text use [start_byte, end_byte] as an evidence
  element instead of a string." and, when the front matter holds a key, "Literal title, author and
  date are valid only as credits of this work." (code text): replaced as parts 1 and 5 say.
  `TEXT_STARTS_FACT` and `LONG_SUMMARY` are extended as parts 1 and 7 say.
- Amendment 8, part 4, "The graph, search, the host and the web app change nothing": that holds for
  amendment 9's build too. Part 6 names a change that the graph session may make.

### Scope of amendment 9

- **May change** (paths under `apps/mdfy-pipeline/`):
  - `src/memory_os/harness_validation.py`:
    - `Plan.credits`, and the front-matter read in `prepare`;
    - `credit_ranges` in `prepare`'s set of refused envelope keys;
    - `text_starts`'s drop of starts that are not allowed;
    - the quote facts of `_selected_ref`'s `harness_evidence_range`, and the proposal's claim ID
      on the error `build_reduced` hands to `drops.observe`;
    - the signatures of part 4 and the removal of credit keys in `resolve_text_proposal`;
    - `example_proposal`'s keys to omit;
    - `build`, `_render` and `_front` for the credits and the `credit_ranges` line, on the source
      render only; the view note `build` renders as a check carries neither.
  - `src/memory_os/harness_enrich.py`:
    - `PROMPT`'s sentences, `TEXT_STARTS_FACT`, `LONG_SUMMARY` and `first_prompt`;
    - in `run`: `parts` in the text route's BOUNDARIES, the removal of credit keys beside
      `normalise_proposal`, and `HARNESS_FRONT_MATTER`;
    - `HARNESS_FRAGMENT_STARTS`'s `added`;
    - the two lines of `CODE_LINES`.
  - `src/memory_os/harness_note_reader.py` and `scenarios/harness_note_reader.py`, byte-identical:
    the check of `credit_ranges`, the reason `harness_credit_ranges`, and `credit_ranges` in the
    result.
  - A new `tests/test_harness_amendment9.py`.
  - Fixtures under `tests/fixtures/harness_a9/`, invented data only:
    - copies of the kept proposals and `attempt.json` files the ACs replay: the a6 gate's 23 and
      the a7 check's 4 (E1, E2 and N's two);
    - the sources they need: `en47k.md`, the seven front-matter sources, the term sheet and
      `m-minutes-no-word`;
    - the invented sources of AC-56 to AC-60;
    - the before-build fixtures of AC-56 and AC-60.
  - Earlier Harness tests, only where AC-61 allows.
  - `tests/fixtures/host_vocabulary.json`, only if its test lists code values.
  - `docs/architecture/MAP.md`: the reader's row, only if it names what `read_note` returns. The file
    holds another session's uncommitted changes, which are kept.
- **Copied to the test stand** for AC-61, as the build leaves them, under
  `apps/mdfy-pipeline/`: the seven files amendment 8 named,
  `src/memory_os/harness_enrich.py`, `src/memory_os/harness_validation.py`,
  `src/memory_os/harness_worker.py`, `src/memory_os/harness_structured.py`,
  `src/memory_os/harness_broker.py`, `src/memory_os/harness_note_reader.py` and
  `scenarios/harness_note_reader.py`. Nothing else in the stand changes.
- **Order.** Amendment 9 is built on amendments 7 and 8 as built.
- **Must not change:**
  - `harness_worker.py` (INDEX.md and the block-file names stay as they are), `harness_structured.py`,
    `harness_broker.py`, `scenarios/compact_note_reader.py`, the `door_*` modules, `converters/`,
    `reader.py`, `text_guide.py`, `fragment_metadata.py` and `model_config.py`.
  - Outside the module: `apps/server/` (`PipelineProcess.ts` and `PipelineResult.ts` included),
    `apps/search/`, `apps/web/`, and the graph's code and tests in the test stand.
  - The one-fragment rule, `harness_evidence_range` and every other code, `REASONS`, `CHECKS`, the
    class contract and its digest, the review, re-check, batches and drop table, `MAX_FIELDS`, the
    budgets and limits, the three attempts, `enrich_format_version`, the meaning of `eligible_runs`,
    and the structured route's task and BOUNDARIES.
  - Notes already published: none is rewritten.
- **Keeps working:** AC-1 to AC-55 as written and as replaced, notes published without
  `credit_ranges`, and their readers.

### Open questions of amendment 9

- 2026-12-08 · [non-blocking] Only the key `date` is a front matter's date (part 5). The corpus
  uses no other date key. If the owner wants `created`, `published` or `updated` taken, he decides
  which one wins when several are present. That would be a new decision.
- 2026-12-08 · [non-blocking] Part 6's change is the graph session's to make. Until then
  front-matter credits are not seeded (option (b)'s behaviour), and this module is ready for it.
- 2026-12-08 · [non-blocking] Decision 361 moves text and Markdown to Docling later. That change
  must keep the front matter as a leading span that is not eligible, or hand the credits to the
  Harness another way. Otherwise part 5 stops finding them.
- 2026-12-08 · [non-blocking] A wrong organisation name refused in a chapter's topic drops the
  whole topic under decision 360's table, and Contents then skips that chapter. AC-62's reading
  counts such drops. Narrowing a drop to the description is product request 328's ground, not this
  amendment's.
- 2026-12-08 · [non-blocking] Signature A finds cuts at a part's bounds only. A cut at another byte
  number, such as an offset from `grep -b`, is not marked. E2 has four accepted quotes that begin
  mid-word whose cause is unclear, and G2 has nine spans that end mid-word. Part 1's sentence covers
  every byte number, and AC-62's reading lists mid-word evidence.
- 2026-12-08 · [non-blocking] With the credits in the header, a front-matter title reaches search's
  embedder as a note's topic (`cut.py` lines 345–346). After part 6, the graph's model also
  receives the title and date as seed lines. The graph's module docstring still says front matter is
  never read or sent (`note.py` lines 1–6). This follows from decision 362, and the Harness runs on
  the synthetic layer only. If the Harness ever runs on the natural layer, this flow needs its own
  word from the owner, named in that consent.

### Verifier reading of amendment 9 2026-12-08

One independent Verifier read amendment 9 once. It checked the text against:
- this module's code (`harness_validation.py`, `harness_enrich.py`, `harness_worker.py`, both reader copies,
  `converters/text.py`, `door_steps.py`, the host vocabulary and its test);
- the server's `PipelineProcess.ts` and `PipelineResult.ts`, search's `cut.py`, the web app's `noteContents.ts`;
- the test stand's graph (`note.py`, `batch.py`, `run.py`) and compact reader;
- the root-cause report, the a7 live check and the a6 gate (reports, figure checks, kept diagnostics, logs);
- product decisions 360 and 362.

No model, stand or network was used. The findings are in the product session's
the evidence kept outside the repository.

What holds:
- The Verifier's own replays reproduce every figure the amendment names:
  - E2's candidate of 27 claims, with the same 11 items and 49 claims dropped and `author` refused
    `harness_literal`;
  - AC-58's table of ranges and fragments, and the ten refusals raised as `t3.title`;
  - stand A's attempt 1 at 38 claims and G1's at 51, with their start counts;
  - AC-60's claim counts and `credit_ranges` for all seven sources, and the corpus's 21 front matters;
  - `en47k.md`'s 33 parts, with parts 5, 10 and 22;
  - the two signatures' hits on the 27 kept proposals, and no other.
- Part 1 fixes the interface that caused the unit confusion. The one-fragment rule and the literal evidence rule
  stay. Logging shifted refs is consistent with decision 360, and part 2 with amendment 5 and decision 360.
- The front-matter parse converts nothing and takes only a value whose bytes equal it. The credits are the work's
  own credit by decision 362.
- `credit_ranges` breaks no version-1 reader: the host's `verifyNote`, the Harness reader, search, the graph and the
  web app. It changes the digests only as amendment 8 already allowed.
- Every block, key and code value fits the relay's forms, and no reserved key is used.
- The budget is plausible from the receipts, and the scope covers the changes.
- The module's Harness tests pass before the build (481).

There is no blocking finding.

- 2026-12-08 · [non-blocking] Part 1's task sentence opens "Every number in BOUNDARIES ... counts UTF-8 bytes",
  but `parts` now holds `start_char` and `end_char`, and a repair's `finding_excerpts` ranges are not listed. Say
  "every offset ... (… parts start_byte and end_byte, finding_excerpts) ...; only parts start_char and end_char
  count characters".
- 2026-12-08 · [non-blocking] Part 1's "2,854 bytes before" is the indented diagnostics copy. The worker receives
  compact JSON: 1,553 bytes before and 5,915 after for `en47k.md`. Both fit one `read`.
- 2026-12-08 · [non-blocking; correct in place before the build] `build` also renders the view note as a check
  (`harness_validation.py` line 948). With the front matter masked, the reader's new equality check refuses it. The
  text should say that this check render carries neither the credits nor `credit_ranges`.
- 2026-12-08 · [non-blocking; correct in place before the build] AC-60's packets carry `candidate_sha256`, which the
  credits change: say "candidate digests aside", as AC-51 does. G1's `gpt-assistant-hiring` attempt 1 is refused
  before the build, so either record its fixture with its disallowed starts also removed, or leave it out of the
  comparison.
- 2026-12-08 · [non-blocking; correct in place before the build] AC-58 (ii): two kinds of slice bind rather than
  cross. A slice with no shift (an ASCII-led part) is the part itself. The last part's slice is cut short at the
  view's end and stays inside that part. Restrict (ii) to slices that end past their part, and let AC-59 count those
  that stay inside their part.
- 2026-12-08 · [non-blocking] Part 3's quote facts for a span with a negative start or `start >= end` have no
  fragment, and `first_range` would not fit the relay's form. Give facts only for
  `0 <= start < end <= source_bytes`, and count `quote_chars` with undecodable bytes ignored.
- 2026-12-08 · [non-blocking] Several wording points:
  - signature B: "a value that holds a multi-byte character and whose UTF-8 bytes occur at `start`";
  - part 5: a value over 4,096 characters is `not_literal`;
  - the sentence "The host takes this work's …" is not true for an outcome other than `taken`;
  - with a `%YAML` directive, the closing delimiter is the span's last line;
  - part 7's sentence goes at the end of `LONG_SUMMARY`;
  - AC-62's running total: the a7 report gives about 2.14 after that run.
- 2026-12-08 · [non-blocking] With the credits in the header, a front-matter title reaches search's embedder as a
  topic. After part 6, the graph's model also receives the title and date. This follows from decision 362 and stays
  on the synthetic layer. If the Harness later moves to the natural layer, that change should name this flow.

Architect's response, 2026-12-08: findings 3 to 5 (view render, AC-60's packets and G1's fixture, AC-58 (ii) and
AC-59) and every non-blocking finding were corrected in place in amendment 9's own text; the last one is an open
question of amendment 9. Nothing built, stored or decided changes, and the status stays.


Live acceptance of amendment 9, 2026-12-08: AC-56 to AC-61 pass by the build's tests. AC-62 ran live on
three runs of `en47k.md`, the term sheet and `m-minutes-no-word`, at USD 0.233.
- Its units part passed: no quote crosses a fragment, and no shift signature appears in 7 proposals.
- Its front-matter part passed.
- Its organisation part failed: one of three runs named every chapter's organisation right, two named
  a wrong one for chapter 2, and every review step accepted it.
On the root cause (one clause of a prose description, with no contradicting passage) the owner decided,
in product decision 363, to keep the reviewer-only check. The organisation part of AC-62 is accepted as
that known limit, and no host check is built. Separate open defect: the later-ref rule of the final
check (`harness_validation.py`, about lines 1877–1879) can discard an earlier window's objection on
position alone, as in R2's attempt 2; it is left to a later amendment.

## Amendment 10 2026-12-08 · Every file the owner places becomes a Markdown base, and the Harness describes that base: first slice

This amendment follows six answers the owner gave on 2026-12-08. The last two are his structured
answers to this section's own open questions.

1. **The allowed list.** The question was what to do with new text files on a test stand, given
   that the Harness describes only files from the allowed list. His answer was to remove the list
   for the stand, so the test stand takes any text.
2. **Pictures, scans and transcripts.** These, from any file he places on that stand, may go to
   DeepSeek V4.1 Flash through OpenRouter. He places only test files without personal content.
3. **The Harness reads only Markdown.** In his words, translated: "Why do we feed it to it in that
   form at all? We have Docling. We must pass only Markdown to the Harness. Well, at most also
   pictures."
4. **Docling for everything.** In his words, translated: "make all files be processed by Docling.
   Absolutely all. It eats everything. Then we have raw Markdown, and the raw Markdown we pass on to
   the Harness. And there may naturally be other artifacts, such as pictures. Audio and video: yes,
   they first go through transcription, and then that text goes, say, through Docling, or is simply
   put raw into Markdown, and that's all. The input to the Harness must be as simple and
   standardized as possible, since we must parse all formats beforehand into the needed structure."
5. **Only Docling.** Asked what happens when Docling does not take a file, he chose "Only Docling":
   such a file stays without a note, with the reason it was refused. So on the stand the earlier
   reader is not Docling's fallback (part 7), and the Docling holds an ordinary file meets are fixed
   in this slice (parts 9 and 10).
6. **Audio and video on the Harness.** Asked whether media moves to the Harness and loses its
   playback-time links until the time map is built, he answered "Yes, move to the Harness"
   (part 4).

The stand's instance is `layer = "synthetic"` and runs with `MEMORY_OS_DSH_PROFILE=synthetic`.
The Harness stays on Flash. No route falls back to the earlier Enrich, and under the profile no
conversion falls back to the earlier readers.

**The design.** Conversion turns every file into one stored Markdown base, and the Harness
describes that base's body for every kind, media included. The Harness checks the description
against that body. It no longer uses the original file or the Docling receipt's structure for the
check.

**This is large, so the amendment is a first slice.** The slice makes every format the owner can
place on the stand end in a note the Harness described: text, Markdown, Word, presentations,
spreadsheets, pictures, PDF with text and with scans, audio and video. A file Docling refuses ends
without a note, with its reason. The slice has these parts:

- part 1: the `all` rule;
- part 2: its log fact;
- parts 3 to 6: one Harness input for every kind, built from the stored base;
- part 7: conversion under the profile is only Docling;
- part 8: what is lost;
- part 9: the PDF pixel account, so that an ordinary multi-page PDF is not held;
- part 10: the other Docling holds an ordinary office file meets.

The later slices are listed under "Next slices", and each needs its own amendment. The size of
this slice is given under its scope.

The specification carries one status, so it is `draft` again until one Verifier reads this section,
and nothing of it is built before that reading. Earlier parts are not edited. The passages it
supersedes are quoted under "Replaced wording of amendment 10", and where this section and an
earlier one differ, this section holds.

### What was checked in the code and the logs

All of this was read in this working copy (`apps/mdfy-pipeline/`) and in the test stand's copy
(`apps/`), whose `harness_enrich.py` and `door_steps.py` are byte-identical to it.
No model or stand was run.

- `harness_enrich.authorize` (lines 251–275) refuses `egress_not_allowed` / `route_refused` unless
  `model_config.egress_summary(eff, job)[0] == "listed"` for both `harness_generate` and
  `harness_review` (line 265). `egress_summary` (`model_config.py` lines 1455–1473) answers
  `all` as soon as one matching rule has `sources = "all"`. So a text rule `all` to the
  Harness provider and model refuses every file, even though `Policy.decide` (lines 1425–1444)
  would allow it with no page limit. This is the only place in the module that requires
  `listed`. `harness_worker.py`, the broker, `harness_validation.py`, both note readers and
  `door_steps.py` read no egress scope. `door_steps.py` calls `authorize` once (line 672) and
  logs a refusal as `HARNESS_NOT_PUBLISHED` with `reason` and `harness_reason` (line 709).
- The test stand's log of 2026-12-08 holds two `HARNESS_NOT_PUBLISHED` lines, `reason=egress_not_allowed`
  `harness_reason=source_refused`. These are two new files outside the stand's listed text rule.
  Its rules for `pages`, `transcripts` and search are `all`.
- The graph's Harness route needs no change. `extract_graph_allows` (the stand copy's
  `model_config.py` line 1848) judges `extract_graph` and `extract_graph_harness` by
  `Policy.decide` and returns `scope: "all"` when an `all` rule matches. `harness/config.py`
  (`egress_check`, line 61) logs `EGRESS_DECIDED` with that `scope`. `extraction/run.py` (lines 185–208)
  and `inbox/backfill.py` (lines 381–390) filter other notes' blocks only when the scope is
  `listed` or another source is judged not allowed (`extraction/egress.py`, `filtering`, line 29).
  With an `all` rule the graph already reads any text note and shows other sources' blocks unfiltered.
  The same stand rule serves the graph's jobs, so changing it to `all` widens the graph too, as
  the owner's answer says.
- The server assumes no listed rule. `GraphRun.ts` refuses the graph button only on `egress`
  `none` (lines 423 and 445), and `config check` rows already carry `egress` `all`.
- The relay (`PipelineProcess.ts`) drops a whole line that carries a key it does not know. `egress`
  is already one of its code keys (line 132) and a `code` key of `tests/fixtures/host_vocabulary.json`,
  and `config check`'s `MODEL_ROLE` line already logs it.


For parts 3 to 7. Nothing was run but read-only scans of the stand's log.

**What the Harness reads today.**
- `describe` (`door_steps.py` lines 724–728) sends every non-media item to `_describe_harness`
  under the profile. `_describe_harness` takes only `text`, `html` and `pdf` (lines 668–670). Every
  other kind logs `HARNESS_NOT_RUN reason=unsupported_pilot_kind` and ends
  `skipped / model_not_configured`.
- Media under the profile keeps the speech description (`speech/guide.py`, guide version 5).
- For `text`, the Harness already reads the base body. `_verified_text_body` (lines 570–577)
  converts the file again and requires the stored base to equal that conversion. The Harness
  reads `split_note(source.markdown)[1]`, which is the stored base's body. Docling's text trial
  (`docling_comparison.prepare_text`) writes the same `converted.body`. So a text note's
  Harness input is the same bytes on either converter.
- For `html` and `pdf`, the Harness also reads the stored base's body (`split_note(base["markdown"])`).
  It takes its spans, `CHUNKS`, the evidence catalog and the publication map from the Docling
  receipt through `harness_structured.load_receipt` and `source_spans` (lines 17–47 and 172–188).
  `load_receipt` maps only `html` and `pdf` to a mode (line 20).

**The note already embeds the body it describes.**
- `harness_note_reader.read_note` recovers the described source from the note's fragments. It
  checks `source_sha256` and `source_bytes` against that recovered source, not against any file.
- The source is whatever body `run` was given (`_render`, `harness_validation.py` line 1034). The
  base's header is merged into the note's header (line 1034).
- So a Harness note of any base reads with both reader copies and with the graph's compact
  reader, with no format change. One exception is the media base's header (next point).

**The media base.**
- Conversion turns media into a Markdown base (`speech/timeline.py`, `build_base`). Its header
  holds `converter: whisper`, `kind: media`, `speech_timeline_version: 1`, `transcript_sha256` and
  `timeline_sha256`.
- Its body is `## Time Contents`, then `## Transcript` with one line per segment,
  `- <a id="speech-sN"></a>[h:mm:ss](#speech-sN) text`, then an HTML-comment appendix of timeline
  records (lines 116–166).
- The graph treats any note whose header holds `speech_timeline_version` as a speech note of
  guide version 5 (`note.py`, `_is_speech`, lines 251–262). Its speech reader would refuse a
  Harness note that carries that key (`guide_version_not_read`).
- A Docling media trial exists (`docling_media_trial`, mode `local-media`). It is gated to listed
  digests and is not on the default route.

**Docling's eligible ranges for each mode.**
- **Office** (pdf, docx, pptx, xlsx): the receipt's `items`. `source_spans` marks every item but a
  `picture` eligible. A picture item renders as `![label](<digest>.assets/<sha>.png)`,
  followed in the same item by the `read_pages` reading of that picture
  (`docling_office_trial.py` lines 1150–1158). So a picture's reading is not eligible today.
- **Image** (`docling_image_trial.py` lines 286–330 and 400–430): the OCR text and each
  `read_pages` reading ("Visual transcription" / "Visual description") are paragraph items, which
  are eligible.
- **Web** (html, epub) and **delimited** (csv): eligible ranges are stored as `spans` in the
  provenance and checked by the receipt readers (`read_web_receipt`, `read_csv_receipt`).
- Every receipt reader checks:
  - the receipt's digest against the provenance;
  - the note's digest;
  - the Markdown body's digest.

  They read local files only.

**Earlier readers' bases.** These are the fallback when Docling holds, fails or is unavailable.
- Most store their eligible `spans` in the provenance (`pptx_reader.py` line 178,
  `sheet_reader.py` line 188, `local_document` at `door_steps.py` line 159, and the reader results
  at `door_steps.py` line 491).
- The text base stores none and is converted again.

**Conversion on the stand.** It has the profile and no text role, so `docling_route.decide` sends
every switched kind to Docling (`qualified`): pdf, docx, pptx, xlsx, html, epub, csv and image.
- TXT and Markdown are `kind_not_switched` and keep the text converter. Product decision 361 moves
  them to Docling later, with a host hint for Markdown. SPEC-090 records that the host sends no
  format for text and that guessing the mode is forbidden.
- Media keeps whisper.

**The owner's PDF on the stand.**
- It was held `comparison_office_pdf_book_limit` and read by the earlier PDF reader, with nine
  `PAGE_READ` lines.
- The hold is the office route's pixel account (`docling_office_trial.py` lines 60–160). For every
  page it adds `2 × out` pixels at scales 1, 2 and 3 to the retained total, and it holds above
  `PIXELS = 96_000_000`.
- For an A4 page (595 × 842 pt) that is about 14.0 million retained pixels a page, and the
  largest transient (scale 3) is about 40.6 million, both by the formula of lines 100–135. The
  account is every page's retained total plus that one transient: 82.7 million for three A4 pages
  and 96.7 million for four. So any A4 PDF of more than three pages is held, well inside the
  separate 128-page limit (`pdf_page_limit`). (An earlier draft of this section said six pages; it
  left out the transient.)
- The comment says the worker retains every page's outputs at once. So the account matches the
  worker as built, but it is a trial-sized guard, not a product limit.

**Size.** `harness_validation.prepare` refuses a source over `MAX_WINDOW = 64 KiB` (line 653), and
`source_view` refuses one over the same limit on the text route. The structured route's limit was
32 KiB (`harness_structured.SOURCE_LIMIT`).

**Relay.** `kind`, `reader` and `route` are code keys, and `source_bytes` is a counter
(`PipelineProcess.ts` lines 101 and 125, and the fixture). A code value has no dash, so
`docling-comparison` cannot be a `reader` value.

For parts 7, 9 and 10, read after the owner's answers of 2026-12-08. Nothing was run; the PDF
figures are computed from the account's own formula.

**The fallback.**
- `_default_docling` (`door_steps.py` lines 414–456): when `docling_route.classify` answers
  `fallback`, it removes the attempt's files, logs `DOCLING_FALLBACK` with
  `reason=docling_<held|failed|timeout|unavailable>` and `docling_reason`, sets
  `flow.route = "earlier"` and returns `None`. The caller (lines 360–368) then runs
  `_earlier_convert` in the same unit.
- `classify` (`docling_route.py` lines 161–192) gives `held` for a scope, unsupported or normalize
  stage, `unavailable` for a runtime miss, `timeout` for a timeout and `failed` for every other
  error. A `SourceError("source_limit")` is classified `held` and falls back too. Any other source
  error, a superseded attempt and a configuration defect already end the unit with no fallback.
- `decide` (lines 144–154) also sends a switched kind to the earlier reader before any attempt,
  with `docling_unavailable` once the runtime is marked unavailable, or `source_restricted` for a
  page-limited source.
- The four `docling_*` reasons are `trace_only_reasons` of `tests/fixtures/host_vocabulary.json`,
  not result reasons. The host's `serviceReasons` (`apps/server/src/PipelineResult.ts` line 153)
  does not know them. A unit ending with one would not show a generic reason: `serviceReason`
  throws, and the item's observation fails `invalid_response` (`PipelineResult.ts` line 480,
  `PipelineClient.ts` line 234). The server's `PipelineVocabulary.test.ts` (lines 107–126) requires
  every fixture reason to pass `serviceReason`, and every trace-only one to fail it.
- The web app's `reasonWords` (`apps/web/src/processingWords.ts`, the table `reasonTable` at line 51)
  shows a code it does not know as the code itself.
- The host accepts a skipped description only for the reasons of `descriptionSkipped`
  (`PipelineResult.ts` lines 207–209), and a failed one only for other reasons (line 264). For a
  media item it accepts `skipped` only with `model_not_configured` or `speech_text_not_authorized`
  (line 257).
- The module's kinds are `text` (Markdown included), `media` and the eight switched kinds (pdf,
  docx, pptx, xlsx, html, epub, csv, image). No other kind reaches conversion.

**The PDF worker and its guards.**
- The worker's PDF options (`docling_structured_child.py` lines 96–118) set
  `generate_page_images=True` at `images_scale=2.0`, with `generate_picture_images` and
  `generate_parsed_pages`. A scanned page's picture is taken from that retained page image
  (lines 739–760), and its encoded bytes count toward `IMAGE_LIMIT` (24 MiB).
- `guard_pdf_rasters` (lines 1122–1190) charges, against what the preflight left of `PIXELS` and
  `RASTER_BYTES`, every crop (each at most 4096 px on an edge and 12 million pixels) and every
  repeated render of a page and scale. The first render of each page and scale is prepaid by the
  preflight. A render whose page size is not the preflight's fails `pdf-geometry-mismatch`.
- The preflight (`pdf_geometry`, `docling_office_trial.py` lines 60–160) also holds
  `pdf_geometry_unsupported` on any `UserUnit` or `ObjStm` name, because PDFium does not report
  `UserUnit` and one could hide inside an object stream. Object streams are the usual layout of a
  PDF written since PDF 1.5, so this alone holds many ordinary PDFs.
- It holds `pdf_raster_limit` when one render's buffer passes 4096 px on an edge or 12 million
  pixels. At scale 3 the buffer is 4.5 times the page in points, so a page whose long side passes
  910 pt (about 32 cm), or whose area passes about 1.18 A4 pages, is held. A4 and US Letter pass;
  US Legal and A3 are held.
- Docling is not installed in this working copy, so whether Docling 2.99.0 frees page images after
  each page batch when `generate_page_images` is off was not read. Part 9 measures it first.
- The default route caps a Docling attempt at 240 s (`MEMORY_OS_DOCLING_TIMEOUT_SECONDS`, at most
  1,200).

**The office holds** (`docling_office_trial.py`; each reason is prefixed `comparison_office_`):

| Hold | Trigger | An ordinary file meets it | In this slice |
|---|---|---|---|
| `pdf_book_limit` | The account above: an A4 PDF of more than three pages | Yes | Part 9 |
| `pdf_geometry_unsupported` | An `ObjStm` name | Yes | Part 9 |
| `pdf_geometry_unsupported`, `pdf_geometry_invalid` | A visible `UserUnit`; a page box that is not finite, empty or not a right-angle rotation | Rarely | Kept |
| `pdf_page_limit` | No pages or more than 128 | Long books | Kept |
| `pdf_raster_limit` | One render over 4096 px or 12 million pixels | Large page formats | Kept |
| `word_table_ownership` | Any table in a Word document (line 385) | Yes | Part 10 |
| `picture_input_limit` | A picture that is not PNG or JPEG, such as EMF, WMF, GIF or TIFF (lines 271 and 431) | Yes | Part 10 |
| `picture_count_limit` | More than 16 pictures (`visual_input.MAX_DECODES`, line 277) | Yes | Part 10 |
| `slide_shape_ownership` | A top-level slide shape that is not a text shape, picture or frame, such as a group or a connector (line 506); a text item that matches no shape or several (line 842) | Yes | Part 10 |
| `sheet_kind` | A chart sheet (line 174) | Yes | Part 10 |
| `sheet_drawing_ownership` | A chart or drawn shape on a worksheet (line 578) | Yes | Part 10 |
| `sheet_content_budget` | The module's own sheet reader left content out: a large sheet, a long cell, cut text (line 566) | Larger books | Part 10 |
| `word_hidden_or_unowned_picture` | A picture the module's own Word reader did not render, such as one in a text box (line 434) | Sometimes | Part 10 |
| `word_text_ownership`, `word_picture_ownership`, `slide_picture_ownership`, `sheet_name_ownership`, `sheet_table_ownership`, `sheet_display_ownership`, `sheet_merge_ownership`, `sheet_picture_ownership`, `sheet_missing_value`, `picture_ownership` | Docling's output does not match the module's own reading of the package, item by item | Sometimes | Part 10 |
| `item_ownership` | Docling's reply repeats an item ID or gives a location that is not a mapping (line 874) | Not expected | Kept |
| `pdf_page_ownership`, `pdf_region_ownership` | An item's page or box lies outside the PDF's pages (lines 885–899); the renderer and the crops use them | Not measured | Kept |
| `visual_slot_ownership` | A picture Docling returns matches no picture slot (line 1039, in `read_office_slots`) | Sometimes | Kept as a hold for a checked file; part 10 for an unchecked one |
| `sheet_grid_limit` | A sheet over 100,000 cells or a book over 500,000 | Large books | Kept |
| `projection_limit` | The package sent to the worker passes 32 MiB | Large files | Kept |
| `package_part_type` | A part of an unexpected type (line 298) | Rarely | Kept |
| `picture_decode` | A picture that does not decode, or passes 4096 px or 12 million pixels | Rarely | Kept |
| `sheet_merge_invalid`, `sheet_display_ranges` | A merge reference is malformed; a table's cells do not match its rendered values | Not known | Kept (the second is not reached for an unchecked table) |
| `source_limit`, encrypted, legacy binary, not a presentation | The file itself | Rarely | Kept |

Most ownership holds check fidelity: that every item Docling gives is owned by a place in the
package. They are not resource guards. Four are structural checks of Docling's reply that the
renderer and the crops depend on: `item_ownership`, `pdf_page_ownership`, `pdf_region_ownership`
and `visual_slot_ownership`.

### 1 · `authorize` admits a rule with `sources = "all"`

In `authorize`, the route condition `egress_summary(eff, job)[0] != "listed"` becomes
`egress_summary(eff, job)[0] not in ("listed", "all")`. Nothing else in `authorize` changes, and
neither does the order of its checks:
- profile and layer `synthetic` with a file and a policy (`profile_refused`);
- a configured job (`model_not_configured`);
- the provider's address, `cloud` locality, no forwarding, the model, the request and one `use`
  (`route_refused`);
- `none` and `local` still refuse `route_refused`;
- `policy.decide(provider, "text", model, digest)` must allow the digest with no page limit
  (`source_refused`);
- a key (`model_not_configured`).

Under an `all` rule `decide` allows every digest with no page limit, so `source_refused` cannot
arise. Under a listed rule nothing changes: an unlisted digest and a page-limited entry are still
refused `source_refused`. An `all` rule is accepted only where every other check holds, so only on a
synthetic-layer instance under the synthetic profile. An instance of any other layer stays refused
whatever its rules say.

`authorize` records on the `Keys` it returns which kind of rule covers the item. The rule uses the
item's material: `text` for every kind but media, `transcripts` for media (part 4). It does not
depend on the order of the rules:
- `Keys.egress` is `all` when, for both jobs, some rule that could match the job's provider, model,
  the instance's layer and that material has `sources = "all"`;
- otherwise it is `listed`;
- the class default is `-`.

For `text` that is `egress_summary`'s answer. For `transcripts` the same test is made with
`model_config._rule_could_match` and the material `transcripts`, the predicate
`Policy.transcript_consent` uses. It is named here because `model_config.py` must not change and
offers no public form of it.

A media item also needs the route rule of the route check, which is unchanged: `egress_summary` of
each job must answer `listed` or `all`.

### 2 · The log names the kind of rule

`HARNESS_HANDOFF_VERIFIED`, which `run` logs once an epoch before any model call, gains
`egress=listed|all` from `keys.egress`. A `keys` without the attribute (a plain tuple, as some
tests pass) logs `-`. The line already carries the operation, `item_id`, `sha256` and `epoch`
through the trace envelope. So a reader of the log alone can tell which kind of rule admitted each
described item, and `HARNESS_NOT_PUBLISHED` with `source_refused` or `route_refused` still tells a
refusal. No new block or key is added: `egress` is an existing `code` key (≤ 30 characters, no
dash) that the host relay already knows. No reserved key is used.

### 3 · One Harness input for every kind: the stored base

Under the profile, `describe` sends every item to `_describe_harness`, media included. The input
is the same for every kind: the body of the item's stored base note, and the eligible ranges of
that body. `run` always gets `structured=None`, so it is the text route, which has been tested
since amendment 1.

**Verification before any byte leaves.**
- The base equals `_note(base["markdown"])`, its `sha256` equals the item's `note_sha256`, and
  the provenance's epoch is the item's epoch.
- The source file still has the item's digest and identity, checked without a new limit:
  - media: describe's streaming check as now (`_media_identity`, a SHA-256 read in 1 MiB blocks,
    the identity checked again before and after, `door_steps.py` lines 731–756), with its 2 GiB
    bound;
  - text: `read_source_text`, as now;
  - every other kind: `read_verified_input` with `limit_reason="source_limit"` and the limit its
    converter read the file with: `reader.MAX_SOURCE_BYTES` for office, delimited and image, and
    `local_document.MAX_SOURCE` for web. `docling_comparison.SOURCE_LIMIT` (16 MiB) is no longer
    used here.
  - A changed source raises `SourceError` and ends `source_changed`, as on every route now.
- The eligible ranges are ascending, apart, inside the body and on UTF-8 boundaries, and at least
  one holds non-space text.
- Any other failure is `section_map_invalid`, with `harness_reason` naming the check, and no
  request is made.

**Where the eligible ranges come from**, by the base's reader:

| Base | Eligible ranges | Value of `reader` (part 6) |
|---|---|---|
| Text converter (TXT, Markdown) | As now: converted again and compared (`_verified_text_body`), with `source.spans` (front matter not eligible) | `text` |
| Docling, office mode (pdf, docx, pptx, xlsx) | The receipt read by `read_office_receipt`. Every item but a picture, plus, inside a picture item, the bytes after its `![…](…)` link (the picture's reading). The link stays not eligible. Inside a Word paragraph item, each inline picture's link range (the item's `placements`) is masked the same way, and the text around it stays eligible. | `docling` |
| Docling, image mode | The receipt read by `docling_image_trial.read_receipt`. Every item but a picture, as `source_spans` does. | `docling` |
| Docling, web (html, epub) or delimited (csv) mode | The provenance's `spans`, after `read_web_receipt` or `read_csv_receipt` passes | `docling` |
| Media, trial-listed (`docling_media_trial`) | None. Its base is not a whisper base, so `read_base` refuses it, and it ends `failed / section_map_invalid`, which the host accepts for media. It must not end `skipped / section_map_unavailable`, which the host refuses for media. | - |
| Media (whisper) | Each `## Transcript` row's text bytes in the body: the entity-escaped text after the row's anchor, its time link `[h:mm:ss.mmm](#speech-sN)` and the space that follows. `read_base` gives offsets in the logical transcript, not in the body, so the ranges are found in the body row by row and checked against `read_base`'s segments. The headings, anchors, time links, Time Contents and appendix are not eligible. The base is first checked by `speech.timeline.read_base`. | `whisper` |

**An earlier reader's base.** Under the profile nothing produces one for a switched kind (part 7),
and TXT and Markdown keep the text converter, which is not a fallback. A base an earlier reader
stored for a switched kind has no Docling receipt. Such a base can be one stored before this build,
or one a trial-listed digest got (part 7). `_describe_harness` ends it
`skipped / section_map_unavailable`, as `describe` already does for a legacy PDF, with
`harness_reason=earlier_base` in the log, and sends no request. The host accepts that result
(`descriptionSkipped`). Starting the file again (a full epoch) converts it with Docling.

`load_receipt` maps every Docling mode, not only html and pdf. It finds the trial through
`docling_comparison.listed(kind, digest)` and otherwise `docling_route.trial_for(kind)`, which
answers for every switched kind; `docling_comparison.select`'s default answer covers html and pdf
only. It chooses the receipt reader by the item's kind, not by the trial's mode:
- `read_office_receipt` for pdf, docx, pptx and xlsx;
- `read_web_receipt` for html and epub;
- `read_csv_receipt` for csv, whose trial from `trial_for` has mode `None` (`TRIAL_MODES` has no
  csv), which is accepted for csv;
- `docling_image_trial.read_receipt` for image.

Which receipts it accepts:
- a receipt of status `ready`;
- a receipt of status `failed` whose `reason` is `comparison_chunks_missing`,
  `comparison_chunk_reference_invalid` or `comparison_chunk_coverage_invalid`. Every default-route
  Docling converter keeps the base when chunk projection fails, and writes such a receipt. Part 3
  reads only the receipt's items, spans and digests, never its chunks, so these bases are
  described like any other.
- Any other receipt that is not ready ends `skipped / section_map_unavailable` with no request,
  and `harness_reason` names the receipt's reason. Such reasons include
  `comparison_reserved_marker` and `comparison_csv_range_invalid`. Every receipt reason is
  `comparison_` followed by lowercase letters, digits and underscores, within 72 characters, so it
  fits `harness_reason`'s form. A reason that does not fit is logged as `receipt_not_ready`.

Each receipt is read only to verify the base and to find its eligible ranges. Its `CHUNKS`, evidence catalog and structured guide are
no longer given to the Harness.

**What the Harness receives.** It gets nothing but Markdown text with masked ranges. A picture
reaches it as the text `read_pages` read from it, inside the Markdown. Giving the Harness the
picture files themselves is a later slice.

**What stays the same.**
- A Harness failure is the unit's result, as now. There is no other route.
- An instance without the profile is unchanged.

### 4 · Media under the profile

- **Which media.** `describe` sends a media item to the Harness only on a file-mode instance of
  layer `synthetic` (`roles.effective`). Under the profile on any other layer, media keeps the
  speech guide as now: there `authorize` refuses every item `profile_refused`, so moving its media
  would only end it without a description.
- **Authorization.** `authorize` takes the item's material. A media item needs transcript consent
  for both jobs: `policy.transcript_consent(provider, model, digest)`, otherwise `source_refused`.
- **A refused media item** ends `skipped / speech_text_not_authorized`, the reason the host accepts
  for a skipped media description. `HARNESS_NOT_PUBLISHED` keeps the exact refusal: `reason`
  `egress_not_allowed` or `model_not_configured`, and `harness_reason` such as `source_refused`.
  A media item that `authorize` admits and that later fails ends `failed` with its reason, as any
  kind does.
  Every other kind is judged as now by `policy.decide(..., "text", ...)`. On the stand the
  `transcripts` rule to Flash is `all`, which is the owner's second answer. This also keeps the
  module's rule that a recording's transcript goes to a model only with consent for that
  recording and recipient.
- **The note's header.** The Harness note of a media base leaves out `speech_timeline_version`,
  `transcript_sha256` and `timeline_sha256` from the merged header. It keeps `kind: media`,
  `converter: whisper`, `media_kind`, `container` and `duration_ms`. So the graph does not take it
  for a speech note of guide version 5. It reads it through `_harness_note`, as any Harness note.
- **What media loses under the profile.**
  - The speech description (guide version 5) and `summarize_speech` are not run.
  - The playback-time links of guide version 5 (the app's player and search's time citations) are
    not produced. The time links `[h:mm:ss](#speech-sN)` stay in the note's body as text and
    in-note anchors.
  - `guide_wire.read_note` is not used for such a note.
  - The stored base, with its timeline, is unchanged, so a later slice can map the note's
    fragments back to times.
- **The graph.** Until the graph's session lets a note with `kind: media` count as `transcripts`
  material, the graph treats this note as `text`. On the stand both rules are `all`, and the
  Harness runs only on the synthetic layer.

### 5 · The publication map stays for html and pdf

For a Docling html or pdf base, `_describe_harness` still hands `harness_structured.publication_map(report)`
as `harness_item_map`. Its items bind to the same body bytes, which are now the note's described
source. So search keeps page and rectangle metadata for those notes. Other kinds get no map, as
now.

### 6 · The log names the Harness input

`HARNESS_HANDOFF_VERIFIED` gains:
- `kind`: the item's kind;
- `reader`: `docling`, `text` or `whisper`, as in the table of part 3;
- `egress`, from part 2.

It keeps `source_bytes`, the body's bytes, and `eligible_bytes`. All three are existing keys of
the relay and the fixture. Their values fit the code form, with no dash. No reserved key is used,
and the server needs no change for them.

`HARNESS_NOT_RUN reason=unsupported_pilot_kind` is no longer emitted under the profile.

### 7 · Conversion under the profile: only Docling

This is the owner's answer of 2026-12-08, "Only Docling". Under the profile (`MEMORY_OS_DSH_PROFILE`
set, the same test `describe` makes), a switched kind is converted by Docling or not at all.
- When `_default_docling`'s attempt ends in a class that falls back today (`classify` answers
  `fallback`), the unit ends `failed` with reason `docling_held`, `docling_failed`,
  `docling_timeout` or `docling_unavailable`.
  - It logs `UNIT_FAILED` with `stage`, `route=docling-comparison` (`docling_comparison.READER`, as
    the function's other `UNIT_FAILED` lines carry), that `reason`, and `docling_reason` naming
    the hold or the error (for example `comparison_office_pdf_page_limit`), as the configure branch
    does now. It logs no `DOCLING_FALLBACK`.
  - The attempt's files are removed as now, and the earlier reader is not started.
  - `CONVERT_ROUTE_FINISHED` has `route=docling`, `fallback=none`, `outcome=failed` and that
    reason.
  - A runtime marked unavailable is still logged by `DOCLING_RUNTIME_CHECKED`.
- When `decide` answers `docling_unavailable` before any attempt, the unit ends the same way:
  `CONVERT_ROUTE_SELECTED` with `route=docling` and `reason=docling_unavailable`, then `UNIT_FAILED`
  with `stage=runtime`, `route=docling-comparison` and `reason=docling_unavailable`.
- A source error, a superseded attempt and a configuration defect end the unit as now.
- TXT and Markdown keep the text converter (`kind_not_switched`), whose body is the bytes Docling's
  text trial writes. Media keeps whisper, as the owner's fourth answer says: transcription first.
- `source_restricted` (a page-limited source) is unchanged: the earlier reader converts it, and the
  Harness then refuses it `source_refused`, as `authorize` requires no page limit.
- The four reasons become result reasons, in the module and the host together, in this slice:
  - the fixture moves `docling_held`, `docling_failed`, `docling_timeout` and
    `docling_unavailable` from `trace_only_reasons` to `reasons`;
  - the server adds the four to `serviceReasons` (`apps/server/src/PipelineResult.ts`, the set
    that starts at line 153), with a comment naming this amendment. Without them the item's
    observation would fail `invalid_response`;
  - the web app adds their words to `reasonTable` (`apps/web/src/processingWords.ts`, line 51):
    - `docling_held`: "the converter held the file back at one of its limits or checks";
    - `docling_failed`: "the converter could not read the file";
    - `docling_timeout`: "the converter took too long";
    - `docling_unavailable`: "the converter is not available on this server".

  So a refused file shows in the app as converted with a failure and that reason, and the
  module's log holds the exact hold or error in `docling_reason`.
- The trial-listed branch (`door_steps.py` lines 342–358) is left as it is, as intended. A listed
  digest is a comparison chosen by hand, and it still falls back to the earlier reader. Under the
  profile its earlier base then ends `skipped / section_map_unavailable` (part 3), so it too ends
  without a Harness note, with a reason.

**Why only under the profile.** The owner answered for the Harness stand. An instance without the
profile either describes with the earlier Enrich, which cannot read a Docling base and so never
takes the Docling route (`earlier_describe`), or converts without a description, where SPEC-090's
fallback keeps a note for every file. Neither was asked about, so both keep the fallback. Part 10
is gated on the profile for the same reason. Parts 7 and 10 need no layer test of their own.
`authorize` already requires the synthetic layer and a file-mode instance under the profile, so a
profile instance of any other layer is refused there and gets no Harness note at all. If such an
instance is ever started, for example when a deployed instance moves to the Harness,
its conversion rules need the owner's word in that change. Part 9 corrects a resource account, so it applies on
every instance, after its measurement.

The stand needs no new job. `read_pages` on Flash with a `pages` rule `all`, whisper and the
Harness pair are all it uses.

### 8 · What is lost, and what replaces it

- **For html and pdf**, the structured route's inputs are gone: `CHUNKS`, the evidence catalog,
  `STRUCTURED_GUIDE`, the language hint and the masking that kept new lines.
  - The Harness reads these bodies on the text route, with its parts, headings and windows
    (amendments 5 and 9).
  - Docling's PDF Markdown carries no page markers. Pages live only in the receipt's item
    locations. Part 5 keeps them for search, but the Harness and the note see none.
  - Where an earlier AC names the structured route's inputs (AC-1's structured handoff, and the
    structured clauses of AC-12, AC-15, AC-45 and AC-55), those clauses hold for describes run
    before this build. Their text-route clauses hold for every kind.
- **The size limit.** The structured route's 32 KiB limit becomes the text route's 64 KiB. A
  base body over 64 KiB still fails `pilot_source_limit`, for any kind. Many books, decks and
  recordings exceed it (next slices).
- **Under the profile**, media loses the speech guide and its time links (part 4).
- **What the Harness sees of a media or Docling body.** The text route masks every byte that is not
  eligible to a space, newlines included (`harness_enrich.py` line 282). So a media body reaches it
  as one line, and Docling bodies lose their line breaks between items. The transcript text is also
  entity-escaped (`_literal`, `timeline.py` line 127), so every ASCII punctuation mark reaches it as
  `&#NN;`. Both are an unmeasured risk to quotes. AC-70 reports it, and a later slice may unescape
  the transcript or keep whitespace-only gaps eligible.
- **Under the profile, a file Docling refuses gets no note** (part 7). Before, the earlier reader
  gave it a base. Its unit ends `failed` with `docling_<class>`, and the log names the hold or error.
- **Under the profile, an office file whose ownership is unchecked** (part 10) gets Docling's Markdown as Docling gives
  it, not proven item by item against the module's own reading of the package. A picture that cannot
  be bound to one package part is not read. Charts are not read. Pictures past the sixteenth, and
  pictures that are not PNG or JPEG, are neither shown to Docling nor read.
- **SPEC-090.** The Harness kinds `text`, `html` and `pdf` (its "Other kinds end
  `skipped / model_not_configured`") are replaced by part 3.

### 9 · The PDF pixel account: an ordinary multi-page PDF is not held

> Steps 1 and 3 of this part, and its "Guards that remain", are replaced by "Part 9 amended after
> its measurement 2026-12-08" below, after the measure-first gate failed. Where they differ, that
> section holds.

The account now reserves what the worker holds at once, not every page's renders. The steps, in
order:

1. **Measure first.** The builder first applies step 2's worker change, and nothing else: the
   options, the page batching and the PDFium scan render. It then runs the worker
   (`docling_structured_child.py`) directly, outside the route, with the script
   `tests/measure/docling_pdf_memory.py`. The test suite does not collect that script.
   - **Files.** Invented PDFs of A4 text pages: 8, 32 and 128 pages, and 9 pages of which 4 are
     scanned.
   - **Setup.** Each run sets `T327_RASTER_GUARD` with limits large enough to admit it, so neither
     today's preflight nor today's guard stops it. No model is called.
   - **Options.** Each file runs on the new options. The old options run only on 8 and 32 pages, for
     comparison.
   - **Peak memory.** The worker process's `resource.getrusage(RUSAGE_SELF).ru_maxrss` at its end,
     in bytes (macOS reports bytes, Linux KiB).
   - **Live pages.** The render hook attaches `weakref.finalize` to every image `bounded_render`
     returns. A per-page count goes up on the return and down on the finalizer. The measure is the
     largest number of distinct pages with a live image at any moment. The scan render of step 2
     runs after conversion and outside that hook, so it is not counted.
   - **Wall time** is recorded too. A run that does not finish within 1,200 s (the timeout
     setting's maximum) is stopped.

   The new options **pass** when every run finishes, and:
   - live pages never exceed `W = 2`;
   - peak(128 pages) minus peak(8 pages) is at most 512 MiB, about 4 MiB a page. An A4 page image at
     scale 2 alone is about 6.0 MB (1190 × 1684 × 3 bytes), so a worker that keeps its page images
     grows by more than that a page;
   - the 9-page run returns 4 scan assets. This holds only because step 2's scan render is applied:
     with `generate_page_images=False` alone, the worker would find no page image
     (`docling_structured_child.py` line 747) and return none.

   They **fail** in any of these cases:
   - live pages exceed 2 on any run;
   - the growth passes 512 MiB;
   - the 9-page run does not return 4 scan assets;
   - a run does not finish within 1,200 s.

   On a failure, Docling keeps page images anyway, and the build stops at this step. The Architect
   then amends this part to convert in page windows within one attempt; that is about 150 more
   source lines. The figures go to the task's evidence either way.
2. **The worker.**
   - It sets `generate_page_images=False`.
   - It pins Docling's page batching so that at most `W = 2` pages are processed at once. The
     builder names the options of the pinned Docling 2.99.0 that do this, for every stage and queue.
   - A scanned page's picture, which came from the retained page image, is rendered after conversion
     by PDFium at scale 2. This runs one page at a time, in the same render lane. Each render uses
     the scale-2 slot that step 3 reserved. The preflight's `pixels` already include that slot, and
     the guard's balance is the limit minus `pixels`. So the scan render is not charged again; the
     next scan starts only after the previous image is encoded and closed. The PNG's bytes still
     count toward `IMAGE_LIMIT`.
   - `guard_pdf_rasters` keeps charging every crop and every repeated render, as now.
3. **The preflight.** `pdf_geometry` reserves three amounts:
   - the retained renders of the `W` consecutive pages with the largest sum;
   - plus the largest transient;
   - plus one scale-2 render for a scan.

   It records `window_pages` in its facts. `pdf_book_limit` keeps its name, and holds only when
   that reservation passes `PIXELS` or `RASTER_BYTES`. By the account's formula:
   - an A4 PDF reserves about 72.7 million pixels and 292 MB, and US Letter about 70.3 million,
     whatever the page count;
   - any page `pdf_raster_limit` admits (up to about 1.18 A4 pages in area) fits with `W = 2`.

   So for such pages the account no longer holds for length; the page limit and the timeout do.
4. **`ObjStm`.** The preflight no longer holds on an `ObjStm` name, and still holds on a visible
   `UserUnit`. A `UserUnit` hidden in an object stream gives one of two outcomes:
   - PDFium and Docling's renderer agree on the page size, so the account is right;
   - the worker's `pdf-geometry-mismatch` ends the attempt, which counts as `docling_failed`.

**Guards that remain.**
- `pdf_page_limit`: no pages, or more than 128.
- `pdf_raster_limit`: one render's buffer over 4096 px on an edge or 12 million pixels.
- `pdf_book_limit`: the reservation of step 3 over 96 million pixels or 384 MB.
- In the worker:
  - every crop and repeated render is charged against that same balance (`pdf-raster-reservation`);
  - `pdf-crop-limit` caps each crop;
  - `pdf-geometry-mismatch`;
  - `IMAGE_LIMIT` (24 MiB) caps picture and scan bytes;
  - the output file limit.
- The attempt's 240 s timeout.

A picture-heavy PDF can still fail the worker's balance, as Docling keeps picture crops to the end.
Under the profile that is `docling_failed` with no note.

### 10 · The other holds an ordinary office file meets

This applies only under the profile (`MEMORY_OS_DSH_PROFILE` set) and on the default route
(`trial.default`), the same scope as part 7. The owner answered for the Harness stand. Without the
profile the office route holds as now and SPEC-090's fallback gives the earlier reader's checked
base. The comparison trial keeps every hold, because there the comparison is the point.

**Ownership becomes unchecked, logged, not a hold.**
- `hold()` raises `Unowned`, a subclass of `Held`, for exactly these reasons, each prefixed
  `comparison_office_`:
  - Word: `word_table_ownership`, `word_text_ownership`, `word_picture_ownership`,
    `word_hidden_or_unowned_picture`;
  - slides: `slide_shape_ownership`, `slide_picture_ownership`;
  - sheets: `sheet_name_ownership`, `sheet_table_ownership`, `sheet_display_ownership`,
    `sheet_merge_ownership`, `sheet_picture_ownership`, `sheet_drawing_ownership`,
    `sheet_missing_value`, `sheet_content_budget`, `sheet_kind`;
  - `picture_ownership`.

  Outside the profile, or on the comparison trial, `Unowned` is handled as `Held`, as now.
- These stay holds in either mode: `item_ownership`, `pdf_page_ownership` and
  `pdf_region_ownership`, structural checks of Docling's reply that the renderer and the crops use.
- `prepare_office` catches `Unowned` once:
  - from admission, it admits again with `unchecked=True`;
  - from `reconcile`, it reconciles again with `unchecked=True`, over a deep copy of the worker
    reply taken before the first `reconcile`, and a fresh slot list. The first `reconcile` changed the reply in
    place (`loc.update`, `item["image"]`) and `admission.pictures`.

  Either way the worker is not started a second time.
- In unchecked mode:
  - admission skips the ownership checks and leaves out a chart sheet;
  - Word tables, slide groups and connectors, and worksheet charts and drawings go to Docling as
    they are;
  - a picture the module's Word reader did not render gets no slot;
  - the items keep Docling's order, text and own locations, and tables are Docling's tables in
    Markdown;
  - an unchecked xlsx table carries no cell ranges, so `render_office`'s xlsx-table block (lines
    1176–1193, the `cells` and `sheet_display_ranges`) is skipped for it, and the whole table
    item is eligible;
  - a picture is read by `read_pages` only if its decoded pixels equal exactly one projected media
    part, as `_image_slots` compares them. In `read_office_slots`, a picture item with no such slot
    is not read and is noted `visual_unread`, instead of holding `visual_slot_ownership`.
    For a checked file, `visual_slot_ownership` stays a hold.
- The receipt records `ownership` (`checked` or `unchecked`) and the reasons met. `read_office_receipt`
  reads both, with its digest checks unchanged. Part 3's eligible ranges come from it as for any
  office receipt.
- The log adds `DOCLING_OWNERSHIP_UNCHECKED` (27 characters) with `kind`, and `docling_reason` for
  the first reason met. Both are existing keys, and no reserved key is used.

**Pictures beyond what can be read** (under the profile only, as above).
- A picture that is not PNG or JPEG (`picture_input_limit`) is pruned from the worker's
  projection, together with the drawing or shape that shows it.
  - Word: a drawing with no local picture is already pruned this way (line 411).
  - PowerPoint and Excel: no such pruning exists today. The slide's or the drawing part's XML is
    edited the same way before it is serialized into the projection.
  - The module's own slot lists (`admission.pictures` and the native reader's picture list) drop
    the same pictures, so that `_slides`' strict `zip` (line 846) and `_image_slots` still pair one
    to one.
  - The picture is noted `picture_unsupported`.
- A picture past the sixteenth (`picture_count_limit`) is pruned the same way and noted
  `picture_limit`. The first sixteen, in package order, are read.
- A picture whose `media_check` fails stays a hold (`picture_input_limit`). That check guards
  against an unsafe or oversized part.
- `picture_unsupported`, `picture_limit` and `visual_unread` are existing reasons of the not-run
  ledger and of the fixture.

**Holds that stay** are the resource, safety and structural holds:
- `sheet_grid_limit` (100,000 cells a sheet, 500,000 a book);
- `projection_limit` (32 MiB);
- `package_part_type`;
- `picture_decode`;
- `source_limit`;
- encrypted, legacy-binary and malformed files;
- `sheet_merge_invalid`, and `sheet_display_ranges` for a checked table;
- `item_ownership`, `pdf_page_ownership`, `pdf_region_ownership`, and `visual_slot_ownership` for a
  checked file;
- the PDF guards of part 9.

**Does an ordinary office file now pass?** Under the profile, yes for the triggers found in the
code. The triggers are a Word table, a picture in a text box, an EMF picture, more than sixteen
pictures, a slide group or connector, a chart or a chart sheet, and a large sheet. Each now gives an
unchecked or pruned conversion, not a hold.

One structural hold may still meet ordinary files, and it is said plainly here.
`pdf_region_ownership` holds a PDF if Docling gives an item a box that runs past the page's edge by
more than 0.01 pt. Text or OCR boxes at a page's edge could do that. How often is not measured.
AC-72 and AC-70 report any PDF it holds. `item_ownership` is not expected on Docling's own IDs.

If AC-70 or AC-72 shows an ordinary file held by any kept hold, it is reported with its reason and
named for a later slice.

### AC-63 · An `all` rule admits any digest on a synthetic instance, and every other refusal stays

- **Verified by:** A new `tests/test_harness_amendment10.py`. It loads models files written to a
  temporary folder by `model_config.load` (invented digests, a stub key by `env`), builds the
  roles, and calls `harness_enrich.authorize`. An offline run with the scripted generator and
  reviewer of the earlier Harness tests reads the trace.
- **Passes when:**
  - With layer `synthetic`, profile `synthetic` and one text rule `sources = "all"` to the
    Harness provider and model, `authorize` returns keys for a digest named in no list, and
    `keys.egress == "all"`.
  - Under the same file, each of the following still refuses with today's code and detail:
    - profile other than `synthetic`, or layer `owner` (its rule given `owner`, `models` and
      `recorded`): `profile_refused`;
    - another base URL, locality `local` (with no rule to it), `forwards_to` set, another model, another request, two
      `use` entries: `route_refused`;
    - a missing job: `model_not_configured`.
  - A models file whose only rule to the Harness provider is an `all` rule naming only `pages`, or
    only another model, is refused by `model_config.load` with `job_without_egress`, so `authorize`
    never sees it. The test expects that refusal. It also builds such an effective configuration
    directly and checks that `authorize` refuses it `route_refused` (`none`).
  - The offline run's `HARNESS_HANDOFF_VERIFIED` carries `egress=all`. A run given a plain tuple
    of keys logs `egress=-`. Every line passes the host vocabulary collector.
- **Trace:** The test's cases and their refusals, and the `egress` value of each run.

### AC-64 · A listed rule works exactly as before

- **Verified by:** The same test file, with the text rule `sources = "listed"`.
- **Passes when:**
  - A listed digest is admitted, with `keys.egress == "listed"`.
  - A digest outside the list is refused `egress_not_allowed` / `source_refused`.
  - A listed entry with `pages` is refused `source_refused`.
  - Where a valid models file can put the two jobs under different rules (one `listed`, one
    `all`), an admitted item gets `keys.egress == "listed"`.
  - The offline run's `HARNESS_HANDOFF_VERIFIED` carries `egress=listed`.
- **Trace:** The cases and their refusals.

### AC-65 · Nothing outside the scope changes

- **Verified by:** `git diff` of the build and the module's whole test suite, including the host
  vocabulary test.
- **Passes when:**
  - Only the files the scope names differ.
  - Every earlier Harness test passes. A test of the structured route's inputs, or of
    `unsupported_pilot_kind` under the profile, may change only as part 8 says. Each such test is
    named with its reason.
  - Every SPEC-090 test passes. A test that expects a hold this slice removes (`pdf_book_limit` on
    a short PDF, `ObjStm`, or an ownership hold on the default route) may change only as parts 9
    and 10 say. Each such test is named with its reason.
  - The fixture's only edit is the four `docling_*` reasons moved to `reasons` (part 7).
  - The server's `PipelineVocabulary.test.ts` passes with the four reasons in `serviceReasons`, and
    gains a case that names them. The web app's `processingWords.test.ts` gains a case that each
    has its words. The server's and the web app's other tests pass unchanged.
  - Without the profile, the office route holds as before, apart from part 9. Every ownership hold,
    `picture_input_limit` and `picture_count_limit` still hold there (part 10).
- **Trace:** The diff's file list, the tests changed with their reasons, and the test counts.

### AC-66 · On the test stand, an invented text file in no list is described, published and shown in the Note panel

- **Verified by:** One live run on the test stand, invented data only:
  1. Copy the scope's seven source files to the stand as the build leaves them, and restart the
     stand. `harness_enrich.py`'s callers in `door_steps.py` change with it.
  2. Write one invented Markdown file of 1 to 3 KB on the synthetic layer's persona, with no
     personal content. Record its SHA-256 and check that it is in no `listed` table of the stand's
     models file. Place it on the stand.
  3. Its describe logs `HARNESS_NOT_PUBLISHED` `harness_reason=source_refused` at USD 0. This is
     the listed rule refusing an unlisted digest, live.
  4. In the stand's models file, set the text rule to the Harness provider and model to
     `sources = "all"` and remove its `listed`. Layer, profile and every other rule stay as they are.
     Restart the stand.
  5. `config check` shows `egress` `all` for `harness_generate` and `harness_review`, and for the
     graph's jobs that share the rule.
  6. Start the file again (a full epoch).
  7. When it is final, read the note over MCP. Open the file's page in a real browser, and record
     the "Note" panel with a screenshot.

  A guard over the receipts stops the run at USD 0.20, the note ceiling. Earlier passes allowed
  USD 0.03 to 0.07 a file. The estimate is recorded before the first paid call, beside the task's
  running total. If the total would pass the owner's USD 3 a task or USD 10 a day, the guard is
  lowered to fit.
- **Passes when:**
  - Step 3's refusal is logged with the file's `sha256` and sends no request.
  - After step 6 the epoch logs `HARNESS_HANDOFF_VERIFIED` with the file's `sha256` and `egress=all`.
    It then logs `HARNESS_SOURCE_ACCEPTED` and the note's publication, and no `HARNESS_NOT_PUBLISHED`.
  - The note read over MCP is the Harness note: route `harness`, model
    `deepseek/deepseek-v4.1-flash`, with `eligible_runs`.
  - The "Note" panel shows that note.
  - The module and host logs hold the same `HARNESS_` lines, and no `RELAY_DROPPED` line drops one.
  - The total reported spend is under USD 0.20 and is listed per step.
- **Trace:** The file's digest, the refused and the accepted epoch's `HARNESS_` lines, the
  `config check` rows before and after, the MCP note's header, the screenshot, and spend.

### AC-67 · Every kind's stored base becomes the Harness input, verified before any byte leaves

- **Verified by:** `tests/test_harness_amendment10.py`, offline. It uses invented bases stored as
  conversion leaves them, one for each row of part 3's table:
  - text and Markdown;
  - Docling office: docx with an inline picture and a picture reading, pptx, xlsx, and a pdf with a
    scanned page;
  - Docling image: a PNG with OCR text and a reading;
  - Docling web (html, epub) and delimited (csv);
  - an office receipt whose ownership is unchecked (part 10);
  - a whisper media base.

  It sets `MEMORY_OS_DSH_PROFILE=synthetic` and uses an `all` rule. A scripted generator and
  reviewer stand in for the models, as in the earlier Harness tests.
- **Passes when:**
  - Each item reaches `run` with the stored base's body byte for byte.
  - Its eligible ranges are the ones part 3 names. In a picture item, the link is not eligible and
    the reading is. In a media base, only segment texts are eligible.
  - Each item publishes a note whose recovered source equals that body.
  - `HARNESS_HANDOFF_VERIFIED` carries the item's `kind`, `reader` and `source_bytes`.
  - Each of these cases fails `section_map_invalid` with its check named, and makes no request to
    either job:
    - a base whose `sha256` is not the item's `note_sha256`;
    - a provenance from another epoch;
    - a receipt whose digest is not the provenance's;
  - A source file changed since conversion ends `source_changed`, with no request.
  - A media source of 20 MB (larger than 16 MiB) is checked by the streaming check and described.
    An image of 20 MB is checked with `reader.MAX_SOURCE_BYTES`, as `docling_image_trial.py`
    reads up to that limit, and described. (An office source over 16 MiB is held at conversion
    and never has a base.)
  - A base an earlier reader stored for a switched kind ends `skipped / section_map_unavailable`,
    with `harness_reason=earlier_base` and no request.
  - A base whose receipt has status `failed` with `comparison_chunks_missing` is described like
    one with a `ready` receipt: the same body and eligible ranges, and a published note. This is
    checked for an office, a web, a csv and an image base.
  - A base whose receipt has status `failed` with `comparison_reserved_marker` ends
    `skipped / section_map_unavailable`, with `harness_reason=comparison_reserved_marker` and no
    request.
  - A trial-listed media base that is not a whisper base ends `failed / section_map_invalid`.
  - Each result passes the server's checks of a describe result (`checkedSnapshot`'s rules,
    reproduced in the test from `PipelineResult.ts` lines 207–209 and 255–268).
  - A body over 64 KiB fails `pilot_source_limit` before any request.
  - No `HARNESS_NOT_RUN unsupported_pilot_kind` is logged.
- **Trace:** Per kind: the reader, the body's digest and bytes, the eligible bytes, the result.

### AC-68 · Media needs transcript consent, and its note is not taken for a speech note

- **Verified by:** The same test file, with a whisper base.
- **Passes when:**
  - With a `transcripts` rule `all` to the Harness provider and model, the media item is admitted
    and described.
  - Without any `transcripts` rule, it is refused with zero requests, even with a text rule
    `all`. It ends `skipped / speech_text_not_authorized`, and `HARNESS_NOT_PUBLISHED` carries
    `harness_reason=source_refused`.
  - `keys.egress` follows the `transcripts` rule: `all` under an `all` rule, `listed` under a list.
  - Under the profile on a layer other than `synthetic`, a media item takes the speech guide as
    now, and the Harness is not called.
  - The note's header has `kind: media` and none of `speech_timeline_version`, `transcript_sha256`
    or `timeline_sha256`.
  - The graph's `note.py`, loaded by path from the test stand as AC-54 did, reads the note through
    `_harness_note` and not its speech reader. The test logs the material it gives.
  - `summarize_speech` is not called under the profile.
- **Trace:** The consent cases, the note's header keys, and the graph reader's result.

### AC-69 · The note format and its readers do not change, and html and pdf keep their map

- **Verified by:** The same test file over every note AC-67 and AC-68 publish.
- **Passes when:**
  - Every note reads with both copies of `harness_note_reader`, which are byte-identical and
    unchanged, and with the graph's `_harness_note`. `enrich_format_version` stays 1.
  - For a Docling html and pdf base, `harness_item_map` binds: `fragment_metadata` produces its
    metadata, with page and rectangle for the pdf.
  - Other kinds hand no map.
- **Trace:** Per note: the readers' results and the metadata's presence.

### AC-70 · On the test stand, every format the owner can place ends in a Harness note shown in the Note panel

- **Verified by:** One live run on the test stand after AC-66 and AC-72.
  Invented data of the synthetic layer's persona only, with no personal content.
  1. Copy the scope's files to the stand as the build leaves them, and restart. Record the stand's
     rules for the graph's jobs. The graph reads a Harness media note as `text` material, so its
     model receives the transcript under the text rule. The stand's graph jobs must also have a
     `transcripts` rule to the same model, so that the module's consent rule for transcripts holds
     for the graph too. If they have none, "Update graph" is not run on the media notes, and that
     is recorded.
  2. Place these ten files:
     - a DOCX with a heading, a table and a picture of printed text (a table held it before part 10);
     - a PPTX of two or three slides with a group shape and a connector;
     - an XLSX of one sheet with a chart;
     - a CSV;
     - a standalone PNG of a printed page;
     - a two-page PDF with one text page and one scanned (image-only) page;
     - an eight-page A4 PDF with text (held `pdf_book_limit` before part 9);
     - a WAV or MP3 of about 30 seconds of synthesized invented speech;
     - an MP4 of about 30 seconds with such speech;
     - a WAV or MP3 of about 10 minutes of synthesized invented speech. The owner's second recording
       ended `failed / model_budget` after about 20 minutes on the speech route. Under the profile
       that route is not run, and this file checks a long transcript against the Harness's own
       cap, deadline and size limit.

     AC-66 already covers Markdown.
  3. When each is final, read its note over MCP. Open each file's page in a real browser, and
     record the "Note" panel with a screenshot.

  Estimate, recorded before the first paid call beside the task's running total:
  - Harness: USD 0.03 to 0.07 a file, from the earlier passes, and up to the note cap for the long
    recording;
  - `read_pages`: under USD 0.01 a picture or scanned page;
  - search's embeddings: under USD 0.01;
  - about USD 0.35 to 0.90 for the ten files.

  Each file is held by the existing note cap, USD 0.20 (`MEMORY_OS_DSH_PILOT_CAP_USD`). A guard over
  the receipts stops the run at USD 1.50. If the total would pass the owner's USD 3 a task or
  USD 10 a day, the guard is lowered to fit.
- **Passes when:**
  - Each file logs `HARNESS_HANDOFF_VERIFIED` with its `kind` and `reader`, then
    `HARNESS_SOURCE_ACCEPTED` and the note's publication.
    - The four media files have `reader=whisper`.
    - The others have `reader=docling`.
    - No file logs `DOCLING_FALLBACK` or a `UNIT_FAILED` with a `docling_*` reason.
    - The DOCX, PPTX and XLSX log `DOCLING_OWNERSHIP_UNCHECKED` where part 10 applies.
  - The MCP note is a Harness note (route `harness`, model `deepseek/deepseek-v4.1-flash`, with
    `eligible_runs`), and the "Note" panel shows it.
  - The picture's, the scanned page's and the DOCX picture's readings appear among the note's
    eligible runs. The DOCX table's cells appear in the note's source.
  - The media notes have no `speech_timeline_version`.
  - Each file's describe time is recorded, from `HARNESS_HANDOFF_VERIFIED` to the publication, with
    the long recording's body bytes.
  - The module and host logs hold the same lines, and no `RELAY_DROPPED` line drops one.
  - Every quote the Harness refused is listed per file with its reason. Each refusal caused by an
    entity-escaped transcript or by masked line breaks (part 8) is marked as such.
  - No file passes the note cap, and the total is under the guard and listed per file.
  - A file that ends otherwise fails this criterion. This includes `model_budget` with any
    `harness_reason` (among them `harness_note_budget` and `deadline`), a Harness stop such as
    `harness_deadline`, `pilot_source_limit`, and any `docling_*` failure. It is reported with its
    code, its `harness_reason` or `docling_reason`, its elapsed time and its spend, and is named
    with the slice that would fix it.
- **Trace:** Per file: the digest, `CONVERT_ROUTE_SELECTED`, `HARNESS_HANDOFF_VERIFIED`, the
  result, the MCP note's header, the screenshot, the describe time and the spend.

### AC-71 · Under the profile a switched kind is converted by Docling or ends failed with its reason; without it nothing changes

- **Verified by:** `tests/test_harness_amendment10.py`, offline, with the Docling attempt stubbed to
  end in each class, and a spy on `_earlier_convert`.
- **Passes when:**
  - With `MEMORY_OS_DSH_PROFILE=synthetic`, each of these ends the unit `failed`, with zero calls
    to `_earlier_convert`, no stored base and no describe:
    - a hold gives `docling_held`;
    - a worker error gives `docling_failed`;
    - a timeout gives `docling_timeout`;
    - a runtime miss, during an attempt and at `decide`, gives `docling_unavailable`.
  - Each logs `UNIT_FAILED` with `route=docling-comparison`, the reason and `docling_reason`, and no
    `DOCLING_FALLBACK`. `CONVERT_ROUTE_FINISHED` carries `route=docling` and `outcome=failed`. The
    attempt's files are removed.
  - Without the profile, each class falls back as SPEC-090 says: `DOCLING_FALLBACK`, then the
    earlier reader's note. SPEC-090's fallback tests pass unchanged.
  - Under the profile, TXT and Markdown are converted by the text converter, and media by whisper.
    A page-limited source still takes the earlier reader (`source_restricted`).
  - The four reasons are result reasons of the fixture, and every line passes the host vocabulary
    collector.
- **Trace:** Per class: the result, the log lines, and the spy's count.

### AC-72 · Ordinary PDFs and office files are not held, and the resource guards stay

> Its measurement and PDF clauses are replaced by "Part 9 amended after its measurement
> 2026-12-08" below.

- **Verified by:** A new `tests/test_docling_holds_a10.py`. It runs the real local Docling worker
  on invented files built by the test, with the page job stubbed, so no model is called. Part 9's
  measurement (`tests/measure/docling_pdf_memory.py`) comes first, and its figures are recorded
  in the task's evidence.
- **Passes when:**
  - Part 9's measurement passes by its numbers, with step 2's worker change applied and nothing
    else:
    - at most 2 live pages on every run;
    - a growth of at most 512 MiB from 8 to 128 pages;
    - 4 scan assets on the 9-page run;
    - every run finishes within 1,200 s.

    Its peaks and times are recorded.
  - Part 9 changes PDFs on every instance, because it is a correction of a resource account, so the
    PDF cases below pass with or without the profile. The DOCX, PPTX and XLSX cases run under
    `MEMORY_OS_DSH_PROFILE=synthetic`. Each is also run without the profile, and there it holds as
    before the build: part 10's other holds are unchanged without the profile.
  - These are converted on the default route and not held. Their receipts show `window_pages` 2
    and a reservation under both limits, and the scans are assets:
    - A4 text PDFs of 8 and 32 pages;
    - a 9-page A4 PDF with 4 scanned pages, whose 4 scans return as assets through step 2's PDFium
      render;
    - a PDF written with object streams;
    - a 20-page US Letter PDF.
  - These are converted and log `DOCLING_OWNERSHIP_UNCHECKED` with their `docling_reason`:
    - a DOCX with a table, whose cells appear in the body as a Markdown table;
    - a PPTX with a group shape and a connector;
    - an XLSX with a worksheet chart and a chart sheet.
  - Each receipt reads with `read_office_receipt`.
  - Two more DOCX cases are converted:
    - with 18 PNG pictures: sixteen are read, and two are noted `picture_limit`;
    - with an EMF picture: it is noted `picture_unsupported`.
  - A PPTX with an EMF picture is converted, and the picture is noted `picture_unsupported`. The
    other pictures of the deck are still read.
  - In the unchecked XLSX, the table item is eligible as a whole, and no `sheet_display_ranges`
    hold arises.
  - A DOCX, PPTX and XLSX that meet no hold give the same body and `ownership: checked` as before
    the build.
  - These are still held, each with its reason:
    - a 129-page PDF: `pdf_page_limit`;
    - an A3 PDF: `pdf_raster_limit`;
    - a visible `UserUnit`: `pdf_geometry_unsupported`;
    - an XLSX over 100,000 cells: `sheet_grid_limit`;
    - a package over 32 MiB: `projection_limit`;
    - a picture that does not decode: `picture_decode`.
  - A worker run whose crops pass the balance fails `pdf-raster-reservation`.
  - A reply with a repeated item ID is still held `item_ownership`, and a PDF item box past the page
    is still held `pdf_region_ownership`, under the profile too.
  - The PDFs of this criterion report whether any meets `pdf_region_ownership`.
  - The comparison trial still holds a DOCX with a table on `word_table_ownership`.
  - Every line passes the host vocabulary collector.
- **Trace:** The measurement table, and per file its result, reason, receipt facts and not-run
  notes.

### Replaced wording of amendment 10

Each earlier passage below is replaced by the text after it. Passages that record what was checked,
decided or authorized before a build are records and stay. The owner amendment of 2026-12-06 is one
of them ("enforces a per-digest synthetic egress rule for each model job"). The owner's answer of
2026-12-08 widens it for an instance whose rule is `all`.

- "What we build":

  > The first selectable Harness profile refuses sources outside the fictional dataset before
  > either model job receives data.

  Now: "The first selectable Harness profile refuses, before either model job receives data, every
  instance whose layer or profile is not `synthetic`, and every source its text rule does not admit.
  A listed rule admits its listed digests, and a `sources = "all"` rule admits every source of that
  synthetic instance (amendment 10)."
- "Runtime and initial model jobs":

  > Configuration must refuse an undeclared recipient or an unapproved dataset.

  Now: "Configuration must refuse an undeclared recipient or an unapproved dataset. On a synthetic
  instance, a text rule `sources = "all"` to the Harness recipient approves every source the owner
  places there (amendment 10)."
- AC-6: "a source outside the fictional dataset" and "the disallowed dataset" now read "a source
  outside a listed rule's list" (amendment 10). An `all` rule is AC-63's and AC-66's.
- The Harness kinds, and the structured route as the input for html and pdf. These come from
  SPEC-081's first sections, amendment 2's structured route, and SPEC-090's "`_describe_harness`
  … describes only the `text`, `html` and `pdf` kinds … Other kinds end
  `skipped / model_not_configured`". Now: "Under the profile the Harness describes the stored
  base's body of every kind, media included, on the text route (amendment 10, parts 3 and 4).
  The Docling receipt only verifies the base and gives its eligible ranges, and for html and pdf
  the publication map."
- Under the profile, a media item's description by the speech guide (`describe_speech`). Now:
  "The Harness describes the whisper base (amendment 10, part 4)."
- Amendment 8, part 3:

  > so every such note holds invented data

  Now: "so every such note holds invented data: a listed source, or, under an `all` rule, a test file
  the owner placed on that synthetic instance (amendment 10)".
- SPEC-090, its summary:

  > When Docling holds the file, fails, times out or is
  > not installed, the earlier reader converts the same file in the same unit.

  Now, under the profile: "the unit ends `failed` with `docling_held`, `docling_failed`,
  `docling_timeout` or `docling_unavailable`, and no earlier reader runs (SPEC-081 amendment 10,
  part 7)". Without the profile it reads as before.
- SPEC-090, what was checked:

  > The Office route holds a PDF that has more than 128 pages, uses `ObjStm` or `UserUnit`, or
  > exceeds the raster budget of 96 megapixels or 384 MB.

  This passage records the route as SPEC-090 found it, and it stays. From this build the route
  holds as SPEC-081 amendment 10, parts 9 and 10 say.


### Scope of amendment 10 (the first slice)

> The worker's and the account's lines, and the size, are restated by "Part 9 amended after its
> measurement 2026-12-08" below.

- **May change** (paths under `apps/mdfy-pipeline/`):
  - `src/memory_os/harness_enrich.py`:
    - `authorize`: the `all` rule (part 1), the material of the item (part 4), `Keys.egress`;
    - `run`: the facts of `HARNESS_HANDOFF_VERIFIED` (parts 2 and 6), and dropping the three speech
      keys from the merged header (part 4). `run` gets `reader` as a keyword argument with the
      default `-`, and takes `kind` from the merged header's `kind`.
  - `src/memory_os/door_steps.py`:
    - `describe`'s profile branch, which now takes media;
    - `_describe_harness`, which takes every kind, builds the input of part 3 and hands the map of
      part 5;
    - a helper that verifies the base and returns its body, eligible ranges and reader;
    - `_default_docling` and the `decide` branch of `_convert`, for part 7;
    - the source check of part 3 and the skipped results of parts 3 and 4.
  - `src/memory_os/harness_structured.py`:
    - `load_receipt` for every Docling mode, through `docling_route.trial_for`;
    - `source_spans` for the picture reading.
  - `src/memory_os/speech/timeline.py`: a function that returns the eligible segment ranges of a
    checked base, built on `read_base`.
  - `src/memory_os/converters/docling_office_trial.py`:
    - `pdf_geometry`'s reservation and its `ObjStm` hold (part 9);
    - `hold`'s `Unowned` class, the unchecked admission, reconcile and `read_office_slots`, the
      skipped xlsx-table block of `render_office`, and the picture pruning in Word, slide and drawing
      XML with the slot lists (part 10).
  - `src/memory_os/converters/docling_comparison.py`: `prepare_office`'s one unchecked retry and the
    receipt's `ownership`, and `read_office_receipt` reading it (part 10).
  - `src/memory_os/converters/docling_structured_child.py`: the PDF options, the page batching, the
    scan render and `guard_pdf_rasters` (part 9).
  - `tests/fixtures/host_vocabulary.json`: the four `docling_*` reasons move from
    `trace_only_reasons` to `reasons` (part 7).
  - New `tests/test_harness_amendment10.py` and `tests/test_docling_holds_a10.py`, with fixtures
    under `tests/fixtures/harness_a10/`, invented data only. Office and PDF files are built by the
    tests.
  - New `tests/measure/docling_pdf_memory.py`: part 9's measurement script, run by hand, not
    collected by the test suite. It writes its figures to standard output for the task's evidence.
  - Tests of SPEC-090 and the office trial, only as AC-65 says.
  - `docs/architecture/MAP.md`: the Harness and Docling rows. The file holds another session's
    uncommitted changes, which are kept.
- **May change outside the module** (paths in the repository), for part 7 only:
  - `apps/server/src/PipelineResult.ts`: the four reasons added to `serviceReasons` (the set that
    starts at line 153), with a comment naming this amendment;
  - `apps/server/src/PipelineVocabulary.test.ts`: one case naming the four, beside "the module's
    failure reasons" (lines 107–126);
  - `apps/web/src/processingWords.ts`: four entries of `reasonTable` (line 51), with part 7's words;
  - `apps/web/src/processingWords.test.ts`: one case for the four words.

  These files may hold the app side's uncommitted changes, which are kept. The repository's own
  rules for a commit apply: two reviewers and a check in a real browser.
- **Rough size:**
  - about 7 source files changed in the module, and the fixture; 2 source files and 2 test files
    outside it;
  - about 670 to 970 source lines in the module:
    - the Harness input (parts 1 to 6), with the source checks, the receipt readers by kind, the
      accepted chunk-projection receipts and the skipped results: about 300 to 400;
    - part 7: about 40;
    - part 9: about 100 to 150, and the measurement script about 80;
    - part 10: about 200 to 300, with the pruning in slide and drawing XML and the slot lists;
  - outside the module: about 10 lines in the server and the web app, and about 20 test lines;
  - about 1,100 to 1,500 test lines with fixtures in the module;
  - part 9's measurement, after step 2's worker change and before the rest of the build;
  - if that measurement fails, a further amendment of about 150 source lines for page windows.

  The structured route's code (`worker_chunks`, `evidence_catalog`, `STRUCTURED_GUIDE`,
  `protected_windows`) is left in place but no longer reached from `describe`. Its removal is a
  cleanup slice.
- **Copied to the test stand** for AC-66 and AC-70: the seven source files, as the build leaves
  them, and the two host source files to the stand's host, so that a refused file shows its reason
  there. The stand's models file changes only as AC-66 says. It needs no new job.
- **Must not change:**
  - in the module:
    - `docling_route.py`;
    - the web, delimited, image, text and media converters, and the earlier readers;
    - the worker, apart from the PDF options of part 9;
    - `model_config.py` and `model_roles.py`;
    - the broker;
    - `harness_validation.py` (the note format and the text route);
    - both note readers;
    - `speech/guide.py` and `speech/guide_wire.py`;
    - SPEC-064;
  - outside the module: the server and the web app beyond the four files above, search and the
    graph. The graph's media material is its own session's change (part 4).
  - every refusal code of the Harness, the order of `authorize`'s checks, the pinned route, budgets
    and prompts;
  - instances without the profile, apart from part 9, which makes their PDF account hold fewer
    files;
  - notes already published.
- **Order.** Built on amendment 9 as built. Part 9's step 2 is built first, then its measurement,
  then the rest.
- **Keeps working:** AC-1 to AC-62 as written and as replaced, with part 8's reading of the
  structured clauses.

### Next slices (each its own amendment)

1. **TXT and Markdown through Docling.** This is product decision 361, with the host's Markdown
   hint. The body the Harness reads does not change, because Docling's text trial writes the same
   body.
2. **Media through Docling.** For example, the existing `docling_media_trial` (WebVTT) on the
   default route. Also the note's map from fragments to times, for the player and search's time
   citations. And the graph's `transcripts` material for a note with `kind: media`, which is the
   graph session's.
3. **Sources over 64 KiB.** Books, long decks and long recordings, by the Harness's windows or a
   split.
4. **Picture files as Harness artifacts.** The picture itself, not only its `read_pages` reading.
5. **Cleanup.** Remove the structured route's unreached code and its tests.

### Open questions of amendment 10

- 2026-12-08 · [answered] **Keep the earlier reader as Docling's fallback?** The owner's answer of
  2026-12-08: "Only Docling". A file Docling does not take stays without a note, with its reason.
  Parts 7, 9 and 10 carry it out.
- 2026-12-08 · [answered] **Media under the profile loses the speech guide's playback links** until
  next slice 2. The owner's answer of 2026-12-08: "Yes, move to the Harness". Part 4 carries it out.
- 2026-12-08 · [non-blocking] **"Only Docling" beyond the profile.** Part 7 applies it under the
  profile only, since the question was asked for the Harness stand. Whether instances without the
  profile drop SPEC-090's fallback too is the owner's word, through the product session.
- 2026-12-08 · [non-blocking] **Unchecked ownership** (part 10) trades proof for coverage: the note
  of such an office file is Docling's Markdown, not proven item by item. AC-72 and AC-70 show what
  it gives. A later slice can add Word table ownership and the other checks back one by one.
- 2026-12-08 · [non-blocking] **Long PDFs and the timeout.** Under the profile a Docling timeout
  leaves no note. The cap is 240 s, and the setting allows up to 1,200 s. AC-72 records the times
  of 32 and 128 pages, from which the stand's setting is chosen.
- 2026-12-08 · [non-blocking] **Escaped transcripts and masked line breaks** (part 8). The Harness
  sees a media body as one line with every ASCII punctuation mark as `&#NN;`, and Docling bodies
  without their line breaks. The effect on quotes is not measured. AC-70 reports each quote refusal
  it causes. A later slice may unescape the transcript or keep whitespace-only gaps eligible.
- 2026-12-08 · [non-blocking] **The app shows the class, not the hold.** A refused file shows
  `docling_held` and the like in words. The exact hold or error (`docling_reason`) is in the
  module's log only. Showing it in the app needs a field in the host's result, which is a later
  change of the app side.
- 2026-12-08 · [non-blocking] **`pdf_region_ownership` on ordinary PDFs** (part 10) is not
  measured. If AC-72 or AC-70 shows ordinary PDFs held by it, a later slice can clip a text item's
  box to its page.
- 2026-12-08 · [non-blocking] **Quality of html and pdf without the structured inputs** is not
  measured. The 15-file gate described its html and pdf files with them. AC-70 shows each kind
  publishes. A quality comparison on the gate's html and pdf files is a separate measurement within
  the budget.
- 2026-12-08 · [non-blocking] **Under an `all` rule, the guard against real data** is the owner's
  word that he places only test files on that stand. The code still refuses any layer and any
  profile but `synthetic`.
- 2026-12-08 · [non-blocking] **Files already on the stand** are described on the next start, a
  full epoch. This includes those refused `source_refused`, and the PDF and any other file an
  earlier reader converted, which part 3 refuses until it is converted again. Their spend counts
  against the same limits.

### Verifier reading of amendment 10 2026-12-08

One independent Verifier read amendment 10 once. It checked the text against this working copy's
`harness_enrich.py`, `door_steps.py`, `door.py`, `harness_structured.py`, `harness_validation.py`,
`harness_note_reader.py` (both copies identical), `speech/timeline.py`, `fragment_metadata.py`,
`model_config.py`, the Docling route, comparison, office trial, image trial and worker, the host
vocabulary and its tests; the server's `PipelineProcess.ts`, `PipelineResult.ts`, `GraphRun.ts` and
`PipelineVocabulary.test.ts`; search's `cut.py`; and the test stand's graph (`extraction/note.py`,
`egress.py`, `harness/config.py`). The working tree has no `apps/graph/`; the main working copy was read. No
model, stand or network was used.

What holds:
- Every line reference of "What was checked" that was spot-checked holds, with the small
  exceptions listed below. The main copy's `harness_enrich.py` and `door_steps.py` are
  byte-identical to this one.
- Part 1: the only `listed` requirement is `harness_enrich.py:265`; `Policy.decide` answers an
  `all` rule before any list; a listed rule still refuses an unlisted digest and a page-limited
  entry; the layer and profile checks come first, so an `all` rule is reachable only on a
  synthetic instance.
- Part 9's figures recompute exactly from `pdf_geometry`'s formula: 14,027,720 retained pixels an
  A4 page and a transient of 40,587,768; 82,670,928 for three pages and 96,698,648 for four;
  2 × 14,027,720 + 40,587,768 + 4,007,920 = 72,651,128 pixels and
  112,221,760 + 163,730,656 + 16,031,680 = 291,984,096 bytes; US Letter 70,282,080. A page at the
  raster limit's largest area (about 592,600 pt²) reserves about 85.9 million pixels and 344 MB,
  under both limits. A4 and Letter pass `pdf_raster_limit`; Legal and A3 do not.
- Every new block, key and value fits the relay: `DOCLING_OWNERSHIP_UNCHECKED` has 27 characters;
  `kind`, `reader`, `egress`, `route`, `fallback`, `outcome` and `reason` are code keys and every
  value named has at most 30 characters and no dash; `docling_reason` and `harness_reason` take the
  72-character reason form; `source_bytes` and `eligible_bytes` are counters; no reserved key is
  used; `window_pages` is a receipt fact, not a log key.
- The note format holds: the Harness reader and the graph's `_harness_note` read any header that
  `prepare`'s envelope admits; a whisper, Docling office, image, web or CSV header carries the five
  required keys and none of the reserved ones; search cuts a versioned Harness note before its speech
  branch; the host's `verifyNote` accepts any `enrich_format_version: 1` note of the item's kind.
- `fragment_metadata` binds a publication map by byte overlap, so part 5's map binds to text-route
  fragments.
- The live estimates are plausible from the earlier receipts.

- 2026-12-08 · [blocking] Part 7 and AC-65, AC-71: moving the four `docling_*` reasons to the
  fixture's `reasons` fails the server's `PipelineVocabulary.test.ts` (lines 107–126): every fixture
  reason must pass `serviceReason`, and `serviceReasons` (`PipelineResult.ts:153`) does not hold
  them, while the server is outside the scope. A unit ending with one does not show "the host's
  generic reason" either: `serviceReason` throws, and the item's observation fails
  `invalid_response` (`PipelineResult.ts:480`, `PipelineClient.ts:234`). Fix: either add the four
  reasons to `serviceReasons` in this slice (one line, named in the scope, the web app's words left
  to the app side), or leave the fixture unchanged until the app side lands both. Correct lines
  7456–7457 and 7658–7659 to say the item's observation fails `invalid_response`.
- 2026-12-08 · [blocking] Part 3, line 7555: the source check by `read_verified_input` with the
  Harness's current limit (`docling_comparison.SOURCE_LIMIT`, 16 MiB, `door_steps.py:688`) reads
  the whole file into memory and refuses a larger one `source_changed`. A media file may be 2 GiB;
  AC-70's ten-minute WAV is about 19 MB at 16 kHz mono. CSV and image conversions accept up to
  50 MiB. Fix: for media, reuse describe's streaming check (`_media_identity`, a chunked SHA-256, the
  identity checked again, `door_steps.py:731–756`); for every other kind, use the limit its
  converter used, with `limit_reason="source_limit"`.
- 2026-12-08 · [blocking] Part 3 and part 4 produce describe results the host refuses. (a)
  `_describe_harness` "fails" an earlier reader's base `section_map_unavailable` (line 7574), but a
  failed describe whose reason is in the host's skipped set throws `invalid_response`
  (`PipelineResult.ts:207–209` and 264). Fix: end it `skipped / section_map_unavailable`, as
  `describe` already does for a legacy PDF. (b) A media item the Harness refuses ends
  `skipped / egress_not_allowed`, and the host accepts a skipped media description only with
  `model_not_configured` or `speech_text_not_authorized` (`PipelineResult.ts:257`). This also
  covers every media item of a profile instance whose layer is not `synthetic`, which until now
  took the speech route. Fix: a media item refused at `authorize` ends
  `skipped / speech_text_not_authorized`, with `harness_reason` kept in the log; AC-68 checks it.
- 2026-12-08 · [blocking] Part 10, lines 7757–7765: "every reason that ends `_ownership`" includes
  structural checks of Docling's reply, not only fidelity: `item_ownership` (duplicate IDs or a
  location that is not a mapping, line 874), `pdf_page_ownership` and `pdf_region_ownership`
  (lines 885–899, a page or box the renderer and the crops then use), and `visual_slot_ownership`,
  which `read_office_slots` raises (line 1039), outside the two retry points. Unchecked xlsx tables
  also lack the `cells` that `render_office` reads (lines 1176–1193). Fix: name the reasons
  `Unowned` covers (the Word, slide and sheet `*_ownership` reasons, `picture_ownership`,
  `sheet_content_budget`, `sheet_kind`), keep the four structural ones as holds, and say that an
  unchecked xlsx table carries no cell ranges, so that block of `render_office` is skipped.
  `word_hidden_or_unowned_picture` (line 434) does not end `_ownership` and stays a hold; add it to
  the table.
- 2026-12-08 · [blocking] Part 9, step 1 cannot be decided as written. The render hook
  (`bounded_render`, `docling_structured_child.py:1148`) sees renders, not releases, so it cannot
  show how many pages hold images at once. The old options on 32 and 128 pages are held by today's
  preflight and charged by today's guard. Fix: run the measurement on the worker directly, with a
  raster guard sized to admit the run; take the peak as the worker process's `ru_maxrss`; count
  the pages whose rendered images are alive with a `weakref.finalize` on every image the hook
  returns; the second condition passes when that count never exceeds `W`.
- 2026-12-08 · [blocking] Part 7's "why only under the profile" and AC-65: part 10 changes
  instances without the profile in a way the owner was not asked about. On the default route a
  file that met an ownership hold fell back to the earlier reader's checked base; after the build
  it gets Docling's unchecked Markdown, and pictures that are pruned are left unread. The owner's
  "Only Docling" was answered for the stand. Fix: apply the unchecked mode and the picture pruning
  only under the profile, as part 7 does, or record the owner's word for instances without it.
  Part 9 corrects a resource account and may stay global after its measurement.
- 2026-12-08 · [non-blocking] Part 3: `load_receipt` finds its trial through
  `docling_comparison.select`, whose default answer covers html and pdf only
  (`docling_route.RECEIPT_KINDS`), and `docling_route.py` must not change. Name
  `docling_route.trial_for(kind)` for the other modes. Also say whether a receipt of status
  `failed` (chunk projection only, such as `comparison_chunks_missing`) is accepted now that chunks
  are not used.
- 2026-12-08 · [non-blocking] Part 3's table: inline pictures in a Word paragraph (`_pieces`, with
  `placements` ranges) sit inside eligible paragraph items, so their links would be eligible. Say
  whether those placement ranges are masked as well.
- 2026-12-08 · [non-blocking] Part 3's media row: `read_base` gives segment offsets in the logical
  transcript, not in the body; the body's row text is the entity-escaped form, and the time link is
  `[h:mm:ss.mmm]`. State that the ranges are each row's text bytes in the body after the link.
- 2026-12-08 · [non-blocking] Part 3 and AC-67 (line 7911): a changed source raises `SourceError`,
  which today ends `source_changed` on every route; keep that reason rather than
  `section_map_invalid`.
- 2026-12-08 · [non-blocking] Part 1 for media: `Keys.egress` comes from the text rules, but a media
  item is admitted by the `transcripts` rules, so the log can say `listed` for a transcript an `all`
  rule admitted. Take it from the rules that admitted the item. Say too that media also needs the
  text route rule, since the route check is unchanged.
- 2026-12-08 · [non-blocking] Scope: say how `run` gets `reader` (a keyword with a default) and that
  `kind` comes from the header. AC-66, line 7855, copies only `harness_enrich.py`, but the build also
  changes its callers in `door_steps.py`; copy the seven source files, as AC-70 does.
- 2026-12-08 · [non-blocking] Part 10's pruning: only Word drawings are pruned today (line 411).
  For pptx and xlsx, the slide or drawing XML must be edited before it is serialized. The module's
  own slot lists must drop the same pictures, or `_slides`' strict `zip` (line 846) fails. AC-72
  covers DOCX only; add a PPTX with an EMF picture.
- 2026-12-08 · [non-blocking] Part 7 leaves out the trial-listed branch (`door_steps.py:342–358`):
  under the profile it still falls back to the earlier reader. Say whether that is intended.
- 2026-12-08 · [non-blocking] Corrections to "What was checked":
  - office assets are written to `<digest>.assets`, not `<digest>.<epoch>.assets`;
  - the caller that runs `_earlier_convert` is `door_steps.py:360–368`;
  - a `SourceError("source_limit")` is classified `held` and falls back;
  - AC-68's graph path is `_harness_note`, not the compact reader alone;
  - part 9: say that a scan render is charged against the slot step 3 reserved.
- 2026-12-08 · [non-blocking] The graph reads a Harness media note as `text` material, so its own
  model receives the transcript under the text rule. AC-70 should record that the stand's graph
  jobs also have a `transcripts` rule.

Six blocking findings remain, so the status stays `draft`.

### Answer to the reading of amendment 10 2026-12-08

- 2026-12-08 · Architect response. Every blocking finding is corrected in amendment 10's text.
  1. The four `docling_*` reasons are added to the server's `serviceReasons`, and their words to the
     web app's `reasonTable`, in this slice. The four host files are named in the scope, with the
     places. AC-65 covers the server's and the web app's tests. The "generic reason" sentences now
     say that the item's observation would fail `invalid_response`.
  2. The source check uses describe's streaming check for media. Every other kind uses the limit
     its converter read the file with, and `limit_reason="source_limit"`.
  3. An earlier reader's base ends `skipped / section_map_unavailable`. A media item refused at
     `authorize` ends `skipped / speech_text_not_authorized`, and the exact refusal stays in
     `harness_reason`. Media goes to the Harness only on a synthetic-layer instance. Under the
     profile on any other layer it keeps the speech guide, so no media description is lost there.
     AC-67 and AC-68 check the results against the host's rules.
  4. `Unowned` names its sixteen reasons. `word_hidden_or_unowned_picture` and
     `sheet_missing_value` are among them, as fidelity checks. `item_ownership`,
     `pdf_page_ownership` and `pdf_region_ownership` stay holds. `visual_slot_ownership` stays a
     hold for a checked file; in unchecked mode an unmatched picture is left unread. An unchecked
     xlsx table skips `render_office`'s cell block, and the hold table gains the missing rows.
     Part 10 now says plainly that `pdf_region_ownership` may still hold some ordinary PDFs, which
     is not measured.
  5. Part 9's measurement runs the worker directly, under an admitting guard. It takes the peak from
     `ru_maxrss` and counts live pages with `weakref.finalize`. It passes at most 2 live pages, at
     most 512 MiB growth from 8 to 128 pages, and 4 scan assets.
  6. Part 10's unchecked mode and picture pruning apply under the profile only. Part 9 stays global.

  Every non-blocking point is taken as well. They cover:
  - `trial_for` and `ready` receipts only;
  - Word placements masked;
  - the media row's body ranges;
  - `source_changed` kept;
  - `Keys.egress` from the admitting rules, with the route rule still needed for media;
  - `run`'s `reader` keyword and its `kind`;
  - AC-66 copying the seven files;
  - pruning in slide and drawing XML with the slot lists, and a PPTX with an EMF picture in AC-72;
  - the trial-listed branch kept as intended;
  - the five corrections to "What was checked";
  - the graph's `transcripts` rule recorded in AC-70.

  Status stays `draft` for the Verifier's check of the corrected lines.

### Verifier check of the amendment 10 fixes 2026-12-08

A second Verifier read the revised amendment 10 once: parts 1 to 10, AC-63 to AC-72, the replaced
wording, the scope and the open questions. It checked them against this working copy's
`harness_enrich.py`, `door_steps.py`, `door.py`, `door_store.py`, `harness_structured.py`,
`harness_validation.py`, both `harness_note_reader.py` copies (identical), `speech/timeline.py`,
`compact_wire.py`, `model_config.py`, the Docling route, comparison, office trial, image trial and
worker, the host vocabulary and its tests. It also read the server's `PipelineProcess.ts`,
`PipelineResult.ts`, `PipelineClient.ts` and `PipelineVocabulary.test.ts`, the web app's
`processingWords.ts` and its test, and the test stand's graph (`extraction/note.py`) with the
module's `scenarios/compact_note_reader.py`. No model, stand or network was used.

**Resolved: the six blocking findings of the first reading.**
1. The four `docling_*` reasons now go to `serviceReasons` and `reasonTable` in this slice, and the
   four host files are named in the scope. `PipelineVocabulary.test.ts` (lines 107–126) then holds.
   `PipelineClient.ts:234` throws `serviceReason(convert.reason)`, so the reason reaches the app.
2. The media source check streams: describe's own loop runs at lines 730–756, with its 2 GiB bound.
   Every other kind reads with its converter's limit:
   - `reader.MAX_SOURCE_BYTES` (50 MiB) for office, csv and image;
   - `local_document.MAX_SOURCE` (32 MiB) for web.

   Both are passed with `limit_reason="source_limit"`, and `docling_dev.read_verified_input` takes that argument.
3. Every describe result the amendment names passes `checkedSnapshot`:
   - non-media `skipped / section_map_unavailable` is in `descriptionSkipped`, and is not
     `speech_text_not_authorized`;
   - media `skipped / speech_text_not_authorized` is accepted at line 257;
   - every `failed` reason named is in `serviceReasons`;
   - a Harness media note takes `verifyNote`'s `enrich_format_version: 1` branch before the speech
     checks.

   A media item cannot end `skipped / no_eligible_text`: `canonical_text` keeps no empty segment.
4. `Unowned` names exactly sixteen reasons. Each is raised in admission (`worksheet_grids`, `admit`,
   `_word_paragraphs` inside `projection`, `_slide_shapes`) or in `reconcile` (`_word_items`,
   `_sheet_items`, `_slides`, `_image_slots`), the two retry points. `item_ownership`,
   `pdf_page_ownership` and `pdf_region_ownership` stay holds. `visual_slot_ownership` stays a hold
   for a checked file.
5. The live-page count, the `ru_maxrss` peak and the admitting `T327_RASTER_GUARD` can be measured on
   the worker as written. One condition cannot be met; see the new blocking finding below.
6. Part 10's unchecked mode and pruning apply under the profile only. AC-65 and AC-72 run the office
   cases without it. Part 9 stays global.

Also checked and found to hold:
- Part 9's figures recompute: A4 72,651,128 pixels and 291,984,096 bytes; US Letter 70,282,080
  pixels.
- The relay takes every new form:
  - `DOCLING_OWNERSHIP_UNCHECKED` has 27 characters;
  - `egress`, `kind` and `reader` are `code` keys of the relay and the fixture, and their values
    `all`, `listed`, `-`, the ten kinds, `docling`, `text` and `whisper` fit the code form;
  - `source_bytes` and `eligible_bytes` are counters, and `docling_reason` and `harness_reason` take
    the 72-character reason form;
  - no reserved key is used, and `window_pages` is a receipt fact that no trace line spreads.
- The runtime collector checks only `reason=` values. `harness_reason=earlier_base` therefore needs
  no fixture entry, as long as the literal is not assigned to a name that contains "reason".
- A Harness media note leaves out `speech_timeline_version`, so the graph's `_is_speech` does not
  take it. `_harness_note` reads it through its `eligible_runs`: `eligible_start` is 0 on a body that
  starts with `## Time Contents`. The store's `finish_accepted_harness_description` takes any kind.
- The files the scope names are enough for parts 1 to 10, apart from finding N6 below.

- 2026-12-08 · [blocking] Part 3, lines 7611–7613: "a chunk-projection failure is part of the
  attempt and ends `docling_failed`, so a stored base always has a ready receipt" is false. Every
  default-route Docling converter keeps the base when `project` or the CSV handoff fails. It writes
  a receipt of status `failed` and returns the note without raising:
  - office: `docling_comparison.py` lines 1004–1031 and 1073;
  - web: lines 805–842;
  - csv: lines 633–665 and 700–724;
  - image: `docling_image_trial.py` lines 427–463.

  The reasons are `comparison_chunks_missing`, `comparison_chunk_reference_invalid` and
  `comparison_chunk_coverage_invalid`; and `comparison_reserved_marker` and
  `comparison_csv_range_invalid`. As written, such a file ends `skipped / section_map_unavailable`,
  so it never gets a Harness note, contrary to AC-70's aim. Read as a requirement, the sentence would
  change `docling_image_trial.py` and the web and delimited converters, which "Must not change" names.
  Fix:
  - delete the sentence;
  - accept a receipt of status `failed` whose `reason` is one of the three chunk-projection codes,
    since part 3 reads only the receipt's items, spans and digests, never its chunks;
  - keep `skipped / section_map_unavailable` for any other receipt that is not ready, with
    `harness_reason` naming the receipt's reason;
  - add both cases to AC-67.
- 2026-12-08 · [blocking] Part 9, step 1, and AC-72: the pass condition "the 9-page run returns 4 scan
  assets" cannot hold "before any other change". The worker takes a scanned page's picture from
  `doc.pages[n].image` (`docling_structured_child.py:747`). With `generate_page_images=False` Docling
  leaves that empty, so each scanned page is logged `scan-image-unavailable` and no scan asset
  returns. Only step 2's post-conversion PDFium render brings them back. The gate would therefore fail
  whatever Docling's memory does, and stop the build for the wrong reason. Fix: run the measurement
  with step 2's worker change applied (the options, the batching and the scan render, whose render
  stays outside the live-page hook) and nothing else, or measure the scan assets only in AC-72. Also
  bound "a run does not finish", for example at 1,200 s, the timeout setting's maximum.
- 2026-12-08 · [non-blocking] N1 · Part 7 and AC-71 say `UNIT_FAILED ... route=docling`, but
  `_default_docling` logs `route=docling-comparison` (`docling_comparison.READER`) on its other
  `UNIT_FAILED` lines (`door_steps.py:441–448`). `CONVERT_ROUTE_FINISHED` takes `flow.route`, which
  is `docling`. Name the value `UNIT_FAILED` carries.
- 2026-12-08 · [non-blocking] N2 · AC-72: "Each is also run without the profile, and there it holds
  as before the build" also covers the PDF cases, which part 9 changes everywhere. Restrict it to the
  DOCX, PPTX and XLSX cases, "apart from part 9", as AC-65 says.
- 2026-12-08 · [non-blocking] N3 · AC-67: "an xlsx of 20 MB" cannot be a base "as conversion leaves
  them", because `prepare_office` holds any source over 16 MiB (`docling_comparison.py:917`). Use an
  image of 20 MB; `docling_image_trial.py:361` reads up to 50 MiB.
- 2026-12-08 · [non-blocking] N4 · AC-63: a file whose `all` rule names only `pages`, or only another
  model, is refused by `model_config.load` with `job_without_egress` (`model_config.py:955–970`).
  So `authorize` never sees it. Expect that refusal, or build the effective configuration in the
  test.
- 2026-12-08 · [non-blocking] N5 · Part 9, steps 2 and 3: the scan slot is reserved in the
  preflight's `pixels`, and the guard's balance is the limit minus `pixels`. Charging the scan
  render against that balance counts the slot twice. Say that the guard either gets the reservation
  without the slot and charges it, or does not charge the render.
- 2026-12-08 · [non-blocking] N6 · Part 9's measurement script (about 80 lines) has no path in "May
  change", but AC-65 allows only the files the scope names. Name its path: under `tests/`, or in the
  task's evidence outside the repository.
- 2026-12-08 · [non-blocking] N7 · `docling_route.trial_for("csv")` has mode `None`, because
  `TRIAL_MODES` has no csv. `load_receipt` should choose the receipt reader by kind and accept that
  mode for csv.
- 2026-12-08 · [non-blocking] N8 · `Keys.egress` for media needs to know whether a matching
  `transcripts` rule is `all`. `Policy.transcript_consent` answers only yes or no, and
  `model_config.py` must not change, so the build has to use `model_config._rule_could_match`. For
  text, `Policy.decide` returns at the first matching rule, so "the rule that admitted" depends on
  rule order when a listed rule and an `all` rule both match. Define `egress` as `all` when a
  matching rule of the item's material is `all` (for text, `egress_summary`), and otherwise `listed`.
- 2026-12-08 · [non-blocking] N9 · Under the profile the Harness sees a media body as one line, and
  Docling bodies lose their line breaks:
  - the transcript text is entity-escaped (`_literal`, `timeline.py:127`), so every ASCII
    punctuation mark is `&#NN;`;
  - the text route masks every byte that is not eligible to a space, newlines included
    (`harness_enrich.py:282`).

  This is an unmeasured risk to quotes, and so to AC-70. Name it in part 8, and have AC-70 report it.
  A later slice may unescape the transcript or keep whitespace-only gaps eligible.
- 2026-12-08 · [non-blocking] N10 · `prepare_office`'s second `reconcile` runs "over the same worker
  reply". The first one changed that reply in place: `loc.update`, `item["image"]` and
  `admission.pictures`. Reconcile a deep copy of the reply, with a fresh slot list.
- 2026-12-08 · [non-blocking] N11 · A trial-listed media digest (`docling_media_trial`) stores a base
  that is not a whisper base, and part 3's table has no row for it. State that it fails
  `section_map_invalid` at `read_base`, which the host accepts. It must not end
  `skipped / section_map_unavailable`, which the host refuses for media.
- 2026-12-08 · [non-blocking] N12 · Parts 7 and 10 are gated on the profile variable alone, while
  part 4 needs a synthetic file-mode layer. If a profile instance of another layer is ever started
  (the product's planned later switch of a deployed instance to the Harness), it would get "Only Docling" and unchecked
  ownership without the owner's word. Consider part 4's gate for both.

The six blocking findings of the first reading are resolved. Two new blocking findings remain, both
introduced by the corrections: the `ready`-receipt sentence and the scan-asset condition of part 9's
gate. Status stays `draft`.

### Answer to the check of the fixes of amendment 10 2026-12-08

- 2026-12-08 · Architect response. Both new blocking findings are corrected as the check proposes.
  1. Part 3 no longer claims that a stored base always has a ready receipt. `load_receipt` accepts
     a `failed` receipt whose reason is `comparison_chunks_missing`,
     `comparison_chunk_reference_invalid` or `comparison_chunk_coverage_invalid`. Any other receipt
     that is not ready ends `skipped / section_map_unavailable`, with `harness_reason` naming its
     reason. Every receipt reason fits that form; one that does not is logged `receipt_not_ready`.
     AC-67 has both cases.
  2. Part 9's measurement runs with step 2's worker change applied and nothing else. The 4 scan
     assets are checked under that condition, in the measurement and in AC-72. A run that does not
     finish within 1,200 s fails the gate.

  Non-blocking:
  - N1: `UNIT_FAILED` carries `route=docling-comparison`.
  - N2: AC-72 says part 9 changes PDFs on every instance and the other holds are unchanged without
    the profile.
  - N3: AC-67 uses a 20 MB image.
  - N4: AC-63 expects `job_without_egress` and checks `authorize` on a directly built
    configuration.
  - N5: the scan render uses the reserved slot and is not charged again.
  - N6: the script is `tests/measure/docling_pdf_memory.py`, named in the scope.
  - N7: `load_receipt` chooses its reader by kind and accepts csv's mode `None`.
  - N8: `egress` is `all` when any matching rule of the item's material is `all`, whatever the
    order. For transcripts it uses `model_config._rule_could_match`, named because
    `model_config.py` must not change.
  - N10: the second `reconcile` runs on a deep copy taken before the first, with a fresh slot list.
  - N11: a trial-listed media base ends `failed / section_map_invalid`.
  - N9 is named in part 8 and the open questions, and AC-70 reports each quote refusal it causes.
  - N12: parts 7 and 10 stay gated on the profile alone. `authorize` already requires the synthetic
    layer under the profile, so a profile instance of another layer is refused there and gets no
    Harness note. Its conversion rules would need the owner's word when such an instance is
    planned.

  Status stays `draft` for the Verifier's check of these lines.

### Verifier closing check of amendment 10 2026-12-08

The same Verifier read the lines this answer changed once: parts 1, 3, 7, 8, 9 and 10, AC-63, AC-67,
AC-70, AC-71, AC-72 and the scope. It did not read the rest of the amendment again. No model, stand
or network was used.

- **Resolved: part 3's receipts.**
  - Every default-route converter keeps its items, spans and digests when only chunk projection
    fails. The office records, web records, csv items and image records are built before `project`
    or the chunk checks of `_csv_handoff` run. So a `failed` receipt with one of the three chunk
    codes verifies its base exactly as a `ready` one does.
  - None of the four receipt readers checks `status`.
  - `comparison_reserved_marker` and `comparison_csv_range_invalid` still end
    `skipped / section_map_unavailable`, which the host accepts for every kind but media. Each
    receipt reason fits `harness_reason`'s form.
  - AC-67 covers the four bases and the refused case.
- **Resolved: part 9's gate.**
  - With step 2 applied first, the 4 scan assets come from the PDFium render, which runs outside the
    live-page hook.
  - Pass and fail are now symmetric, and each run is bounded at 1,200 s.
  - AC-72 states the same condition.
  - `tests/measure/docling_pdf_memory.py` is named in the scope. pytest's default `test_*.py`
    pattern under `testpaths = ["tests"]` does not collect it.
- **The non-blocking points.** N1 to N7, N9, N10 and N11 are taken as proposed. N12 is answered with
  a reason that holds: `authorize` refuses every other layer, and a conversion change for such an
  instance needs the owner's word when one is planned.
- **N8.** Using the private `model_config._rule_could_match` is acceptable:
  - it is a read-only call of the predicate that `Policy.transcript_consent` and `egress_summary`
    already use, so `model_config.py` does not change;
  - the result no longer depends on rule order;
  - AC-68's `keys.egress` cases fail if that predicate changes.
- **No new defect.**
  - Every new code value and reason fits the relay.
  - The trial-listed media row ends in a result the host accepts.
  - The scope names every new file.

No blocking finding remains. Amendment 10 was read once and corrected by 8 blocking findings: six on
the first reading and two on the check of its fixes. Status `ready`.

### Part 9 amended after its measurement 2026-12-08

The builder built part 9's step 2 and ran its measure-first gate. The gate failed, as step 1
foresaw, and the build stopped there. This section replaces part 9's steps 1 and 3 and its
"Guards that remain", and the PDF clauses of AC-72. It was written from the measurement in the
evidence kept outside the repository, and from the source of
Docling 2.99.0 in the worker's pinned interpreter. No model was run.

**What the measurement showed** (peak `ru_maxrss` in MiB; live pages counted with
`weakref.finalize`):

| Options | Pages | Peak | Live pages | Seconds |
|---|---|---|---|---|
| Step 2 | 8 | 2669 | 8 | 11.8 |
| Step 2 | 32 | 3431 | 32 | 17.2 |
| Step 2 | 128 | 6975 | 128 | 41.3 |
| Step 2 | 9, of which 4 scanned | 3438 | 9 (4 scan assets) | 13.0 |
| Old | 8 | 3174 | 8 | 11.8 |
| Old | 32 | 4710 | 32 | 18.9 |
| Step 2 without picture images | 8 | 2402 | 7 | 12.1 |
| Step 2 without picture images | 128 | 4229 | 8 | 39.8 |

- Growth from 8 to 128 pages is 4306 MiB, against the limit of 512, and live pages reach 128,
  against a limit of 2.
- A linear fit of the step-2 runs gives about 36 MiB a live page over a base of about 2380 MiB,
  most of which is the loaded models.
- **Cause**, read in `docling/pipeline/standard_pdf_pipeline.py`:
  - `keep_images` is `generate_page_images or generate_picture_images or generate_table_images`
    (line 488);
  - `_release_page_resources` clears a page's `_image_cache` only when `keep_images` is false
    (lines 566–571);
  - `conv_res.pages` keeps every page to the end of the conversion (lines 820–824).

  The worker needs `generate_picture_images=True` for the picture crops that `read_pages` reads.
  So a one-pass conversion holds every page's images, and batch and queue sizes cannot bound it.
- Even without picture images, the parsed pages and the document grow by about 15 MiB a page. A
  window releases those too.

**What Docling 2.99.0 offers.**
- `DocumentConverter.convert` takes `page_range=(first, last)`, 1-based and inclusive
  (`document_converter.py` line 368, `datamodel/settings.py` lines 18–20).
- The pipeline builds `Page(page_no=…)` only for the pages in that range (`standard_pdf_pipeline.py`
  lines 656–686), so every item's page number is the page's number in the whole file.
- The converter caches its initialized pipeline by its options (`document_converter.py` lines
  609–624), so the models load once for all windows.

**Step 2 stays** as the base of the window design:
- `generate_page_images=False`, so that a window does not also copy its page images into the
  document;
- the PDFium scan render `scan_png`, which is the only source of a scan asset once page images are
  off;
- `RENDER_LANE`, and `pdf_supplements` taking `source`.

The constant `PAGE_WINDOW = 2` is renamed `PAGE_BATCH`, and the batch sizes stay at 2. The window
size is a new value, `window_pages`, which the preflight decides (below). Step 2's
`tests/measure/docling_pdf_memory.py` stays, extended for windows.

#### The window design

The worker converts a PDF in windows of `W` pages, in the same worker process and the same
attempt, under the same 240 s cap.
1. **One converter.** It builds one `DocumentConverter` and calls `convert` once a window. Each
   call gets a fresh `DocumentStream` over the same bytes, `page_range=(first, last)`, and the
   options and limits it passes now. A window whose status is not `SUCCESS` ends the attempt with
   `conversion-<status>`, as now.
2. **Per window**, on that window's result:
   - `repair_pdf_header_spans`;
   - `render_items`, with the picture crops;
   - scan detection and the OCR metrics, the first half of today's `pdf_supplements`;
   - `chunk_document`.
3. **Renumbering.**
   - Every reference of the form `#/<collection>/<n>` in the window's items, aliases, chunks and
     locations (`caption_for`, `picture`, list roots) is renumbered. `<n>` gains the count of that
     collection (`texts`, `tables`, `pictures`, `groups`, `key_value_items`, `form_items`) in
     the earlier windows.
   - A scan asset's ID (`full-page-scan:<page>`) already carries its page.
   - So the first window's IDs are exactly a one-pass conversion's, and the IDs of the whole file
     are unique and continuous, as `item_ownership` requires.
4. **Release.** The worker keeps only what the reply needs from the window: its renumbered items
   with their encoded crops, its chunks, its scan assets, its page sizes and its metrics. It then
   drops the window's result and runs `gc.collect()` before the next window starts. So no page
   image of one window is alive during the next.
5. **The join**, once after the last window:
   - the items are concatenated in window order;
   - the page ordering, the second half of today's `pdf_supplements`, runs once over all items,
     with the scan assets and the page sizes of every window. Items without a page come first, as
     now;
   - the chunks are concatenated in window order, so a chunk never crosses a window's edge;
   - the metrics lists (`ocr_pages`, `ocr_regions`, `losses`, `ruled_header_spans`) are
     concatenated. `ruled_header_spans` is extended, not overwritten. `docling_order`, `tables`,
     `pictures` and `supplements` are computed once over the joined items;
   - `ITEM_LIMIT`, the chunk limit and `IMAGE_LIMIT` count the running totals of all windows.

   The reply then has the shape of a one-pass reply, so `reconcile`, the receipt, `project` (the
   chunk projection) and the publication map read it unchanged.
6. **The receipt** records, in the preflight facts it already stores, `window_pages` (`W`) and
   `windows` (their count).

**What a window's edge loses.** Docling builds structure within a window only. A list or a table
that runs across a window's edge becomes two, a caption on the far side of an edge from its
picture is not linked to it, and a chunk ends at every edge. Within a window nothing changes. A
PDF of `W` pages or fewer converts exactly as in one pass.

#### The account for a window (replaces step 3)

`pdf_geometry` keeps its per-page figures and chooses `W`: the largest value from 1 to 8 for which
the window reservation fits both `PIXELS` (96 million) and `RASTER_BYTES` (384 MB). The window
reservation is the sum of three amounts:
- the retained renders of the `W` consecutive pages with the largest sum;
- the largest transient;
- one scale-2 render for a scan.

If no `W` fits, it holds `pdf_book_limit`. That cannot happen for a page `pdf_raster_limit` admits,
which fits with `W = 2`.

The account still reserves all three scales for every page, as a scanned page needs scale 3 for OCR.
By its formula:

| Page | `W` | Reservation |
|---|---|---|
| A4 | 3 | 86.7 million pixels, 348 MB |
| US Letter | 3 | 83.9 million pixels, 337 MB |
| The largest page `pdf_raster_limit` admits (about 1.18 A4 in area) | 2 | about 85.9 million pixels |
| A small page, a quarter of A4 | 8 | 39.2 million pixels, 158 MB |

The worker reads `window_pages` from the guard's facts. `guard_pdf_rasters` keeps its balance,
the limit minus the window reservation, with three rules:
- a first render of a page and scale inside the current window is covered by the reservation;
- a repeated render and every crop is charged, as now;
- at the end of each window, after the release of step 4, the charges made in that window are
  refunded, because its images are gone. The joined reply keeps only encoded crops and scans, which
  `IMAGE_LIMIT` bounds.

The scan render keeps step 2's rule: it uses the reserved slot, one scan at a time, and is not
charged again.

**Expected peaks**, estimated from the fit above (about 2380 MiB base and about 36 MiB a live
page), for A4 with `W = 3`:
- about 2.5 GiB for 8, 32 and 128 pages alike;
- plus the joined reply, at most about 40 MiB of encoded pictures and scans (`IMAGE_LIMIT`, 24 MiB,
  in base64), and the items' text.

The one-pass figures were 2669, 3431 and 6975 MiB.

**Time.** The one-pass conversion of 128 pages took 36.4 s, and 41.3 s with the worker's start.
Windows add one input opening and one pipeline run start each; the models load once. At `W = 3`, a
128-page PDF is 43 windows. If each window adds at most 1 s, the run takes about 80 s, so 240 s is
enough. The gate below measures it.

**Guards that remain:**
- `pdf_page_limit` (128 pages);
- `pdf_raster_limit` (one render over 4096 px or 12 million pixels);
- `pdf_book_limit`, now meaning that no window of one page fits;
- in the worker:
  - the window balance (`pdf-raster-reservation`);
  - `pdf-crop-limit`;
  - `pdf-geometry-mismatch`;
  - `IMAGE_LIMIT` over all windows;
  - `ITEM_LIMIT` and the chunk limit over all windows;
  - the output file limit;
- the attempt's 240 s cap over all windows.

#### The new measure-first gate

The builder builds the window design in the worker and the account. Before part 10 and the rest,
it runs `tests/measure/docling_pdf_memory.py` on the worker directly, with the guard facts the
preflight gives, and no model.
- **Files.** Invented A4 PDFs of text pages, of 8, 32 and 128 pages. A 9-page A4 PDF with one
  picture on each of pages 3 and 4, and scanned pages 6 and 7. With `W = 3` the windows are pages
  1–3, 4–6 and 7–9, so both pairs straddle a window's edge.
- **Measured:** the peak `ru_maxrss`; the live pages, counted with `weakref.finalize` as before; the
  wall time; and the counts of picture crops, scan assets, items and chunks.
- **Pass** when every run finishes and all of these hold:
  - the live pages never exceed `W` at any moment. The slack is 0: a window's result is dropped and
    collected before the next starts, so a live page of an earlier window is a defect;
  - peak(128 pages) minus peak(8 pages) is at most 256 MiB;
  - peak(8 pages) is at most 2733 MiB, the one-pass 2669 MiB plus 64 MiB;
  - the 128-page run finishes within 120 s, half of the cap;
  - the 9-page PDF gives 2 picture crops, on pages 3 and 4, and 2 scan assets, on pages 6 and 7.
    A one-pass run of the same file, under an admitting guard, gives the same counts on the same
    pages;
  - the item IDs of every run are unique, and every item's page lies in its window.
- **Fail** when any of these does not hold, or a run does not finish within 1,200 s.
  - If only the time fails, the Architect raises `W`'s upper bound or the cap.
  - Otherwise the build stops again for the Architect.
- The figures go to the task's evidence either way.

#### AC changes

- **AC-72.** Its first clause is replaced by the gate above, which passes by its numbers. Its PDF
  clauses now read:
  - **Converted on the default route and not held**, each with `window_pages` and `windows` in its
    receipt:
    - A4 text PDFs of 8 and 32 pages, with `W = 3`;
    - the 9-page PDF of the gate, whose pictures and scans straddle a window's edge;
    - a PDF written with object streams;
    - a 20-page US Letter PDF.

    For the 9-page PDF:
    - both pictures are read (stubbed) and placed on their own pages;
    - both scans are assets on pages 6 and 7;
    - `reconcile`, `read_office_receipt`, the chunk projection and `publication_map` accept the
      joined reply;
    - no chunk crosses a window's edge.
  - **Windowed equals unwindowed when `W` ≥ 8.** An 8-page PDF of quarter-A4 pages is converted
    twice:
    - once by the window path, with `W = 8` from the preflight;
    - once by a single `convert` without `page_range`, under an admitting guard.

    The two replies have the same items, IDs, chunks and metrics, and the module renders the same
    body from them.
  - **Across windows.** A 32-page A4 text PDF with no list or table across a page break gives the
    same Markdown body with `W = 3` as in one pass under an admitting guard. Any difference is
    listed in the evidence and fails the clause.
  - **Still held:** the 129-page PDF (`pdf_page_limit`) and the A3 PDF (`pdf_raster_limit`). A
    worker run whose crops in one window pass the balance fails `pdf-raster-reservation`.
- **AC-70.** The eight-page A4 PDF converts in three windows (`W = 3`). Its trace adds the
  receipt's `window_pages` and `windows`.

#### Scope and size of this correction

- **May change**, in addition to the scope of amendment 10:
  - `src/memory_os/converters/docling_structured_child.py`: the window loop, the renumbering, the
    release, the split of `pdf_supplements` into a per-window and a joined half, the join, the
    running limits, and `guard_pdf_rasters`' window refunds;
  - `src/memory_os/converters/docling_office_trial.py`: `pdf_geometry`'s choice of `W` and the
    window reservation;
  - `tests/measure/docling_pdf_memory.py`: windowed runs, the boundary file and the counts.

  `docling_comparison.py` needs no change for this part: the receipt already stores the preflight
  facts.
- **Size.**
  - Part 9 grows from about 100–150 source lines to about 250–350: the window loop and join, about
    150 to 200; the renumbering, about 40; the guard's refunds, about 20; the account's choice of
    `W`, about 40.
  - The measurement script grows by about 60 lines, and the tests by about 250.
  - The module's source total becomes about 820 to 1,170 lines, and its tests about 1,350 to 1,750.

Status: `draft` for one reading of this part.

### Verifier reading of the amended part 9 2026-12-08

Read: the section above and its pointers in part 9, AC-72 and the scope, against Docling 2.99.0
in the pinned worker environment, `docling_structured_child.py` and `pdf_geometry`. No model or
server was run.

**Confirmed.**

- `DocumentConverter.convert` takes `page_range`, 1-based, inclusive and absolute;
  `_get_expected_page_nos` builds `Page(page_no=…)` with the absolute number. `_get_pipeline`
  caches the pipeline per converter by its class and options hash, so the models load once.
- The release is real. With `generate_picture_images` set, `keep_images` is true, so
  `_release_page_resources` keeps `_image_cache` until the result is dropped. `execute` ends in
  `_unload`, which frees the page and input backends, and the pipeline keeps no reference to a
  result. Dropping the window's result and `gc.collect()` therefore frees its page images. The
  gate's live-page count with slack 0 checks this directly.
- The account recomputes exactly: A4 `W = 3`, 86,678,848 pixels and 348,094,976 bytes; Letter
  `W = 3`, 83,853,792 and 336,763,008; quarter-A4 `W = 8`, 39,220,512 and 157,571,968; the
  largest page `W = 2`, 85,973,268. Each lies within 96,000,000 pixels and 384,000,000 bytes.
- The renumbering by `#/<collection>/<n>` plus the earlier windows' counts gives the one-pass
  shape. `reconcile`, `read_office_receipt` (digests only), the chunk projection (refs through the
  aliases) and `publication_map` see the joined reply as one pass. `guard_pdf_rasters` keys pages
  by `_page_no`, which is 0-based and absolute, so its set stays right across windows.
- The gate decides: every threshold is a number, the counts are compared with a one-pass run, and
  the 1,200 s bound ends a hung run. The AC clauses are checkable, and the "May change" list
  covers the work. `docling_comparison.py` stores the preflight facts, so `window_pages` and
  `windows` reach the receipt without a change there.

**Non-blocking; the Implementer applies them.**

1. Name every ID the renumbering rewrites: `self_ref`, `caption_for`, `picture`, `caption_ids`,
   `members[].id`, the list-group IDs, the chunk refs, and in the metrics `losses[].item` and
   `ruled_header_spans[].id`. The PDF consumers do not read the metric IDs, but the reply then has
   one ID space.
2. Pass `page_range` as a tuple `(first, last)`. `convert` is under `validate_call(strict=True)`,
   so a list is refused.
3. The guard keeps the current window's pages. "A first render in the current window is covered"
   is tested against them, and its window charges are reset when the window ends.
4. Docling's reading-order model merges a paragraph that runs across a page break into one item
   with two provenances (`readingorder_model.py`, `_merge_elements`). One window cannot do that
   across its edge, so such a paragraph becomes two items. State this as an accepted consequence.
   In "Across windows" read "with no paragraph, list or table across a page break". Otherwise a
   correct build fails the clause.

Verdict: buildable and correct. Status `ready`.

### Part 9 gate corrected after the windowed measurement 2026-12-08

The builder built the window design and ran the gate of "Part 9 amended after its measurement".
The evidence is kept outside the repository.
No model was run.

| Pages | `W` | Windows | Peak `ru_maxrss` (MiB) | Live pages | Seconds |
|---|---|---|---|---|---|
| 8 | 3 | 3 | 2293 | 3 | 10.4 |
| 32 | 3 | 11 | 2492 | 3 | 15.1 |
| 128 | 3 | 43 | 3390 | 3 | 46.6 |
| 9, straddling window edges | 3 | 3 | 3211 | 3 | 9.0 |
| 9, one pass | — | 1 | 3272 | 9 | 7.4 |

**Every condition passed but one.** These passed:
- live pages ≤ `W`;
- 8 pages under 2733 MiB;
- 128 pages within 120 s;
- crops on pages 3 and 4 and scans on pages 6 and 7, as in one pass;
- unique IDs, and every page inside its window.

Growth from 8 to 128 pages was 1097 MiB, against the limit of 256.

**Why that condition was wrong.** `ru_maxrss` is a high-water mark. A run of 43 windows meets more
of the allocator's and the models' short spikes than a run of 3, so its peak is higher even when
nothing is kept. The builder found no retention:
- after each window, `gc` shows 3 `Page` objects and 6 PIL images alive;
- a per-window RSS trace on 128 pages moves between about 2.2 and 3.4 GiB with no upward trend.

The resource goal is a memory bound that does not grow with the page count. A difference of two
high-water marks does not measure that.

**A fix made during the build, now part of part 9.** `hybrid_chunker` loaded its tokenizer once a
window, which added about 1.2 GiB to the 128-page run. It is now cached with `functools.lru_cache`
by the tokenizer file, for the life of the worker process. The worker process lives for one
attempt, so the cache holds one chunker for one attempt. Every kind's use of `hybrid_chunker` takes
the cache; the other kinds call it once a process, so nothing else changes. `chunk_document` and
`chunk_references` are unchanged. Part 9's "May change" for `docling_structured_child.py` covers
it.

**How the gate now proves "no growth with page count"**, replacing the condition "peak(128 pages)
minus peak(8 pages) is at most 256 MiB":
- **Reading it.**
  - The window loop calls a module-level hook, `WINDOW_END(index, first, last)`, after each window's
    release and `gc.collect()`. `index` is the window's number from 1, and `first` and `last` are
    its pages. The loop looks the name up in the module at the moment of each call, not once
    before the loop, so the measurement script's assignment takes effect. It is `None` in
    production; the measurement script sets it.
  - The hook reads the worker process's current resident size with
    `psutil.Process().memory_info().rss`. `ru_maxrss` cannot serve here, as it gives only the high
    mark.
  - `psutil` is already in the worker's pinned interpreter as a required dependency of
    `accelerate`, which `docling_ibm_models` and `docling_slim` require, so nothing is added.
  - Only the measurement script imports it, never the worker's conversion path. If it cannot be
    imported, the script stops with that reason and does not pass.
- **The steady trend on 128 pages.** Let `r_k` be the resident size after window `k`. Windows 1 to
  4, the warm-up, are left out. Over windows 5 to 43:
  - the median of `r_34` … `r_43` is at most the median of `r_5` … `r_14` plus 128 MiB;
  - the Theil–Sen slope of `r_5` … `r_43` (the median of all pairwise slopes) is at most 4 MiB a
    window.
- **The absolute peak.** Peak `ru_maxrss` is at most 4096 MiB for 128 pages and for 32 pages. That
  leaves room for the spikes above the measured 3390 MiB, against 6975 MiB in one pass.

**Unchanged conditions:**
- live pages ≤ `W`, slack 0;
- peak(8 pages) at most 2733 MiB;
- 128 pages within 120 s;
- crops and scans on both sides of a window edge equal to one pass;
- unique IDs, and every item's page inside its window;
- every run within 1,200 s.

The growth from 8 to 128 pages is still recorded, without a bound.

**Against the evidence above**, the absolute peak (3390 MiB) and every unchanged condition already
pass. The trend must still be read: the builder reruns the 128-page case with the hook, and that
run's `r_k` series, the interquartile range of `r_5` … `r_43` beside it, and the two trend figures
go to the task's evidence.

**AC-72** takes this gate in place of the one it named.

**Size.** About 10 source lines for the hook, and about 30 lines in the measurement script. The
module's totals stay within the ranges given in "Part 9 amended after its measurement".

Status: `draft` for one reading of this correction.

### Verifier reading of the corrected part 9 gate 2026-12-08

Read: the section above, against `measure-part9-windows.txt`, the pinned worker interpreter and
the built `docling_structured_child.py`. No model or server was run.

**Confirmed.**

- The table matches the evidence: 2293, 2492, 3390, 3211 and 3272 MiB, 10.4 to 46.6 s, 3 live
  pages per windowed run, and a growth of 1097 MiB.
- `psutil` 7.2.2 is installed in a temporary virtual environment and imports under `python -I`.
  The chain holds: `accelerate` 1.15.0 requires `psutil`; `docling_ibm_models` 3.13.3 requires
  `accelerate`; `docling` 2.99.0 requires `docling-slim[standard]`, whose `standard` extra requires
  `accelerate` and `docling-ibm-models`.
- The hook can be read where the section says. `convert_pdf_windows` (line 870) ends each window
  with `del result, doc, found, assets, aliases, proposals` and `gc.collect()` (line 918).
  A call `if WINDOW_END is not None: WINDOW_END(...)` right after that line reads the resident
  size with the window's result already freed. Only `part`, `counts` and the joined lists, which
  are small, are still held there.
- The `hybrid_chunker` cache is recorded correctly:
  - `@lru_cache(maxsize=1)` (line 948) is keyed by the tokenizer file;
  - `docling_comparison.py` starts a new `python -I -B` child for each attempt (lines 148–160), so
    the cache lives for one attempt;
  - the other callers (lines 1085, 1145 and 1201, and the image and media trials) call it once a
    process.
- The absolute bound means something. `PAGE_LIMIT` is 128, so peak `ru_maxrss` ≤ 4096 MiB at 128
  pages bounds every admitted A4 file, not only the tested size.

**Blocking.**

1. **The trend conditions turn on noise, not on retention.** The section itself reports that the
   resident size moves between about 2.2 and 3.4 GiB from window to window. Against swings of that
   size:
   - "`r_43` ≤ `r_5` + 128 MiB" compares two single samples, so a spike in either one decides it;
   - an ordinary least-squares slope over 39 points with a spread of a few hundred MiB has a
     standard error of several MiB a window, so the bound of 1 MiB a window can fail a correct
     build about as often as it passes it.

   The gate then has a clear outcome but does not prove the property. Retention worth catching is
   about one page image a window: one A4 page kept at scale 2 is `2 × 1191 × 1684 × 4` =
   16,045,152 bytes, about 15.3 MiB a window, or about 444 MiB over 29 windows.

   **Fix.** In "The steady trend on 128 pages", replace both bullets with:
   - the median of `r_34` … `r_43` is at most the median of `r_5` … `r_14` plus 128 MiB;
   - the Theil–Sen slope of `r_5` … `r_43` (the median of all pairwise slopes) is at most 4 MiB a
     window.

   Both rules ignore single spikes and still catch one retained page image a window by a factor of
   three or more. Add to the evidence the interquartile range of `r_5` … `r_43`, next to the series
   and the two figures, so the margin can be seen.

**Non-blocking.**

2. Give the hook's signature, for example `WINDOW_END(index, first, last)`, and say that it is read
   as a module global at the call, so that `worker.WINDOW_END = …` in the measurement script takes
   effect.

Verdict: not yet ready. One blocking defect. Status stays `draft`.

### Answer to the reading of the corrected part 9 gate 2026-12-08

- 2026-12-08 · Architect response: the blocking fix is taken as written. The trend is now the
  median of `r_34` … `r_43` against that of `r_5` … `r_14` plus 128 MiB, and a Theil–Sen slope of at
  most 4 MiB a window. The evidence records the interquartile range. The hook's signature
  `WINDOW_END(index, first, last)` and its lookup at each call are stated. Status `draft`.

### Verifier closing check of the corrected part 9 gate 2026-12-08

The fix is applied as written in "The steady trend on 128 pages", and the old bullets are gone:
- the median of `r_34` … `r_43` is at most the median of `r_5` … `r_14` plus 128 MiB;
- the Theil–Sen slope of `r_5` … `r_43` is at most 4 MiB a window;
- the interquartile range of `r_5` … `r_43` goes to the evidence;
- the hook is `WINDOW_END(index, first, last)`, called after the release and `gc.collect()`, and
  looked up in the module at each call.

The gate is decidable and catches one retained page image a window. Status `ready`.

### Part 9 gate, final form 2026-12-08

The rerun with the hook is in the product session's
the evidence kept outside the repository.
- **What failed:** only the steady trend. On 128 pages the median of `r_34` … `r_43` was 2795 MiB,
  against 2320 MiB for `r_5` … `r_14`, and the Theil–Sen slope was 22 MiB a window. In windows
  28–38 the resident size lay between 2609 and 3299 MiB, and in the last three between 2188 and
  2390 MiB. The builder reports that this is native allocator memory, not Python retention: by his
  report, not in the evidence file, 3 `Page` objects and 6 PIL images were alive after each
  `gc`.
- **What passed:** everything else. The peak was 3381 MiB against the 4096 MiB limit (6975 MiB in one
  pass), live pages stayed at 3, and the run took 46.9 s.

The orchestrator decided the final form of the gate; it replaces "How the gate now proves 'no
growth with page count'".
- **The guarantee is the absolute bound.** The route refuses a PDF over 128 pages
  (`pdf_page_limit`). So the gate runs the largest admitted page count, and two hard conditions give the
  bound:
  - `ru_maxrss` ≤ 4096 MiB on the 128-page run;
  - live pages ≤ `W` at every moment, with slack 0.

  This bound is measured on A4 text pages. For every admitted PDF, the raster account bounds a
  window's page images (at most 96,000,000 pixels and 384,000,000 bytes, whatever the page size),
  and live pages ≤ `W` keeps them from piling up. The native memory of the models and the
  allocator is measured, not derived. After each window of the 128-page A4 run it lay between
  1906 and 3299 MiB. A 128-page PDF of other page sizes, or with pictures on many pages, is
  expected to stay under 4096 MiB but has not been measured.
- **A real retention leak is still caught.** Keeping one page image a window would push the
  live-page count above `W`, and that count stays a hard condition.
- **The steady trend is recorded, not judged.** The evidence keeps the `r_k` series, its
  interquartile range over `r_5` … `r_43`, the median rise and the Theil–Sen slope, but they are no
  longer pass conditions.
- **The other conditions stand:** 8 pages at most 2733 MiB, 32 pages at most 4096 MiB, 128 pages
  within 120 s, crops and scans across window edges equal to one pass, unique IDs, every page
  inside its window, and every run within 1,200 s.
- **AC-72** takes this form.

Status: `draft` for one confirming reading.

### Verifier reading of the final part 9 gate 2026-12-08

Read: the section above, against `measure-part9-windows-2.txt` and
`tests/measure/docling_pdf_memory.py`. No model or server was run.

**Confirmed.**

- The figures match the evidence:
  - peak 3381 MiB at 46.9 s;
  - medians of 2795 and 2320 MiB, and a Theil–Sen slope of 22.06 MiB a window;
  - an interquartile range of 530 MiB;
  - live pages at 3.
- The hard conditions agree with part 9 and AC-72: 8 pages ≤ 2733 MiB, 32 and 128 pages ≤ 4096
  MiB, live pages ≤ `W` with slack 0, 120 s, 1,200 s, crops and scans equal to one pass, unique IDs
  and pages inside their windows. AC-72 takes them, and the trend becomes evidence only.
- Live pages ≤ `W` with slack 0 catches a leaked page image. The script counts, per page, the
  live images returned by `DoclingParsePageBackend.get_page_image`, through `weakref.finalize`
  (lines 148–165). An image kept past its window, held anywhere, keeps its page counted, so the next
  window's renders push the count above `W`. Crops and the pypdfium2 scan renders are not counted;
  the guard's balance and the scan slot bound them, as before.

**Blocking.**

1. **The guarantee says more than the gate shows.** "two hard conditions together bound memory for
   every PDF the route admits" holds for page images: the raster account bounds every window's
   images whatever the page size, and the live-page count keeps them from piling up. It does not
   hold for native memory. Native memory is measured, not derived, and only on A4 text pages. On
   them it rose by 474 MiB inside one run. A 128-page PDF of the largest page size (`W = 2`, so
   64 windows) or with pictures on many pages has not been run.

   **Fix.** Replace "So two hard conditions together bound memory for every PDF the route admits:"
   with "So the gate runs the largest admitted page count, and two hard conditions give the
   bound:". After the two bullets that follow it, add:

   "This bound is measured on A4 text pages. For every admitted PDF, the raster account bounds a
   window's page images (at most 96,000,000 pixels and 384,000,000 bytes, whatever the page size),
   and live pages ≤ `W` keeps them from piling up. The native memory of the models and the
   allocator is measured, not derived. After each window of the 128-page A4 run it lay between
   1906 and 3299 MiB. A 128-page PDF of other page sizes, or with pictures on many pages, is
   expected to stay under 4096 MiB but has not been measured."

**Non-blocking.**

2. Make the series figures exact: in windows 28–38 the resident size lay between 2609 and 3299 MiB,
   and in the last three between 2188 and 2390 MiB. As written, "3.0–3.3 GiB" and "2.2–2.4 GiB"
   do not match the series.
3. "3 `Page` objects and 6 PIL images were alive after each `gc`" is not in the evidence file. Add
   it to the evidence, or mark it as the builder's report.

Verdict: one blocking defect, a wording fix. Status stays `draft`.

### Answer to the reading of the final part 9 gate 2026-12-08

- 2026-12-08 · Architect response: the replacement text is taken as written, the series ranges are
  now 2609–3299 MiB and 2188–2390 MiB, and the count of live objects is marked as the builder's
  report. Status `draft`.

### Verifier closing check of the final part 9 gate 2026-12-08

The replacement text is in place, and the old claim "bound memory for every PDF the route admits"
is gone. The series ranges, 2609–3299 MiB in windows 28–38 and 2188–2390 MiB in the last three,
match the evidence. The live-object count is marked as the builder's report.

**Non-blocking.** The 1906 MiB floor in my replacement text holds for windows 5 to 43, not for
every window: window 1 measured 1388 MiB. The fix: read "After windows 5 to 43 of the 128-page A4
run it lay between 1906 and 3299 MiB".

Status `ready`.

### Amendment 10 corrected after its live check 2026-12-08

The live check (AC-70) on the test stand refused two of the invented files: the PNG and the
two-page PDF with a scanned page. The root cause is in the product session's
the evidence kept outside the repository, and the code was read in the main copy
stand's working tree. No model was run for this correction. Where it differs from parts 3, 4 and 8,
this section holds.

#### 1 · Whitespace between items is eligible

**What happened.**
- `harness_structured.source_spans` marks every gap between Docling items, and the tail, as not
  eligible (`add(cursor, a, False)`), even when the gap is only `\n\n`.
- `harness_enrich.source_view` blanks every byte that is not eligible to a space, so every
  paragraph break became two spaces.
- The model quoted that view byte for byte across such a gap. The validator matches a quote only
  inside one eligible range, so it refused `harness_evidence_quote`.
- With the gaps blanked, no item start was an allowed start (`prepare` needs `view[i-1] == "\n"`).
  So a 28,818-byte Docling PDF got one reading window and one part, and amendment 5's long-source
  windows were silently off.

Part 8 named this as an unmeasured risk; it is now measured, and fixed here.

**The rule**, for every Docling mode:
- A span that is not eligible and whose bytes are only whitespace becomes eligible. This covers a
  gap between items, the tail, and the same gaps in the `spans` that web and csv store.
  - In `source_spans` the two calls become `add(cursor, a, not source[cursor:a].strip())`, and the
    same for the tail.
  - For web and csv, `source_spans` applies the same rule to the `spans` it returns from the
    receipt. The rule is applied once, in `source_spans`; `_describe_harness` does not repeat it.
- Touching eligible spans are then merged into one range, so part 3's check ("ascending, apart")
  holds.
- Masks with content stay masked: a picture's link, a Word inline picture's placement, and part 3's
  duplicate readings below.
- The view keeps its real line breaks, item starts become allowed starts again, and amendment 5's
  windows and fragments apply to long Docling bodies.

**Media.** A row's separator is not whitespace only: it holds the next row's anchor and time link.
So:
- `speech.timeline.eligible_ranges` extends each row's range by the `\n` that ends it;
- the `- <a id="speech-sN"></a>[h:mm:ss.mmm](#speech-sN) ` prefix stays masked.

The view then keeps one row a line. A quote across two rows still crosses a masked time link and
is refused, now with the true diagnosis of point 2.

**Accepted consequence.** The note's eligible runs (amendment 8) become fewer and include the
separator whitespace. A quote's published `source[a:b]` may hold `\n\n`. Both note readers already
read runs as byte ranges, so the note format does not change.

#### 2 · A quote across a masked span is diagnosed as such

`quote_facts` reports `absent` for a quote that is in the view but crosses a masked span, and the
repair then says "the quote is not in the source", which is false. That is why three attempts never
converged.
- **The new class.** `quote_facts` gains `found=crosses_masked`, after `casefold` and before
  `local_only`. It applies when the quote's normalised form is found in the view as a whole (masked
  bytes read as spaces) but inside no single eligible range. Its `count` is the number of such
  hits.
- **The repair text.** For that class, `harness_enrich` gives its own text, chosen by `found`
  before the reason table: "the quote runs across text the host withholds, shown as spaces; the
  authorized run ends after «…»; quote within one run." In place of «…», the host gives up to 40
  characters of the eligible text just before the masked span. Masked bytes are never shown.
  `harness_enrich` computes this excerpt where it builds the repair text, from the plan and the
  hit's offset. The excerpt is not added to `quote_facts`' dict: `harness_enrich.py` (line 1191)
  spreads that dict into `HARNESS_QUOTE_REFUSED`, where an extra key would drop the log line, and
  source text must not reach the log.
- **The log.** The finding's `reason` stays `harness_evidence_quote`, so no reason is added. `found`
  is a `code` key of the relay and the fixture, and `crosses_masked` (14 characters, no dash) fits
  its form. The fixture does not change.

#### 3 · A duplicate reading: the page job's reading counts, Docling's OCR of the same picture does not

A scanned page or a picture can appear twice in the body: as Docling's OCR text, and as Flash's
`read_pages` reading. A short line then occurs twice, and quotes become ambiguous
(`harness_quote_ambiguous` on the two-page PDF). Three options were weighed:
- **(a) Keep both, and accept the first of two identical duplicates.** This changes the validator's
  ambiguity rule for every source, and lets a claim cite the weaker reading.
- **(c) Drop one reading from the body at conversion.** This changes the converters and the stored
  bases, against the owner's "raw Markdown".
- **(b) Keep both in the body, and make one not eligible.** This is a change of eligibility only,
  in the same place as point 1. **Chosen.**

**Which one is masked.** Docling's OCR text is masked, and the page job's reading stays eligible:
- the reading reads the whole picture with the configured model;
- Docling's OCR runs RapidOCR, configured for Chinese and Latin, so it reads other scripts worse;
- the reading is the picture's own item, so the claim cites the picture.

**The rule.** An OCR item is masked only when the receipt attributes it to a picture or page that
has an accepted reading:
- **Image mode:** an item whose location carries `docling_ref` for picture `n` is not eligible when
  an item with `origin: "page_model"` and `mode: "scan"` exists for picture `n`. A `describe`
  reading is also `origin: "page_model"` (`docling_image_trial.py`, lines 415–424) but is not
  verbatim, so it does not mask the OCR. The heading, the labels and the reading stay eligible.
- **PDF:** A picture `n` has a reading when the receipt's `office.slots` holds an entry with
  `picture: n` and `outcome: "read"`. On a page whose `full-page-scan:<page>` item has such a
  reading, every other item of that page is not eligible. An item whose `location.picture` is a
  string equal to the `id` of a picture item that has such a reading is not eligible either. A
  picture item itself is never masked by this rule: its link stays masked and its reading
  eligible, as part 3 gives.
- **Word, PowerPoint and Excel:** Docling does not OCR their pictures, so there is no duplicate.

When no reading exists (the page job was not run, refused, or left a picture unread), the OCR text
stays eligible. An item the receipt does not attribute stays eligible: nothing is masked on a
guess.

#### 4 · What part 3 means by a Docling base, by the provenance each converter stores

`_describe_harness` took a provenance without `reader` for an earlier reader's base. The csv
converter stores no `reader`, so the Docling CSV base was skipped `earlier_base`. The converters
store these keys:

| Mode | Provenance keys |
|---|---|
| Office (pdf, docx, pptx, xlsx) | `reader`, `epoch`, `unit`, `note_sha256`, `comparison_receipt_sha256`, `readings` |
| Web (html, epub) | `reader`, `epoch`, `unit`, `note_sha256`, `spans`, `comparison_receipt_sha256`, `readings` |
| Image | `reader`, `epoch`, `unit`, `note_sha256`, `comparison_receipt_sha256`, `readings` |
| Delimited (csv) | `epoch`, `unit`, `note_sha256`, `spans`, `comparison_receipt_sha256` |

**The test.**
- A base is a Docling base when its provenance has a string `comparison_receipt_sha256`, and a
  `reader`, where present, equals `docling-comparison`.
- An earlier reader's base has no `comparison_receipt_sha256`, and only that makes it
  `skipped / section_map_unavailable` with `earlier_base`.
- The receipt reader for its kind then checks the receipt's digest against that key, as now.
- Converters do not change.

#### AC changes

- **AC-67** gains these cases, offline, with invented bases and scripted models:
  - On an image, a PDF and a DOCX base, a quote that runs across a `\n\n` between two items is
    located, and the note publishes. The note's eligible runs include the separator.
  - A quote across a picture's link, and a quote across two media rows, are refused with
    `found=crosses_masked`. The repair text names the end of the run before the mask and shows no
    masked byte.
  - An invented Docling PDF base of about 28 KB with headings logs `reading_windows` of at least
    2. Its fragments begin at headings, as amendment 5 gives a text source of that size.
  - Scanned page with a reading: a short line that occurs in both Docling's OCR and the reading is
    located once, in the reading, with no `harness_quote_ambiguous`. The same base without a
    reading keeps the OCR eligible. The same holds for an image base with OCR and a `scan`
    reading; an image base with OCR and only a `describe` reading keeps the OCR eligible.
  - On a PDF base, the picture item that holds a reading is never masked by point 3: a quote of its
    reading is located, and a text item whose `location.picture` names that picture's `id` is not
    eligible.
  - A Docling CSV base with no `reader` key is described. A base without
    `comparison_receipt_sha256` still ends `skipped / section_map_unavailable` with `earlier_base`.
  - Masked spans with content (picture links, placements, time links) stay masked, and every
    eligible range is checked as part 3 says.
- **AC-70** is run again for the files that ended otherwise, and its passes add:
  - the invented PNG and the two-page PDF with a scanned page publish;
  - a DOCX whose quotes run across paragraphs publishes;
  - the 28 KB Docling PDF logs `reading_windows` of at least 2;
  - no `harness_quote_ambiguous` is caused by a duplicate reading;
  - every `crosses_masked` refusal is listed per file.

  The spend is estimated before the run, under the owner's limits.

#### Scope and size of this correction

- **May change** (under `apps/mdfy-pipeline/`):
  - `src/memory_os/harness_structured.py`: `source_spans` and a helper for whitespace gaps and
    merging, applied once there for every Docling mode, web and csv `spans` included; the masking
    of duplicate OCR (point 3);
  - `src/memory_os/door_steps.py`: `_describe_harness`, the Docling-base test of point 4 only;
  - `src/memory_os/speech/timeline.py`: `eligible_ranges` including each row's ending `\n`;
  - `src/memory_os/harness_validation.py`: `quote_facts` only, for `crosses_masked`. The note
    format and the text route do not change; this is an exception to "Must not change";
  - `src/memory_os/harness_enrich.py`: the repair text chosen by `found`, with its excerpt
    computed there and kept out of the log;
  - `tests/test_harness_amendment10.py`, with invented fixtures.
- **Must not change:** the converters, the receipts, the stored bases, the fixture, the note
  readers, the server and the web app.
- **Size:** about 120 to 180 source lines (spans and duplicates about 80, the diagnosis about 40, the
  media rows and the base test about 20), and about 300 to 400 test lines.

Status: `draft` for one reading of this correction.

### Verifier reading of the live-check correction 2026-12-08

Read: the section above, against the test stand's working tree
(`apps/mdfy-pipeline/src/memory_os/`), the root-cause report, and the stand's
receipts of the invented PNG (`92853c68…`) and the two-page PDF (`253af452…`). No model or server
was run.

**Confirmed.**

- **Point 1.**
  - `source_spans` (`harness_structured.py`, lines 80 and 98) adds every gap and the tail as not
    eligible. On the text route `source_view` (`harness_enrich.py`, line 297) blanks them.
  - `source_view` already merges touching eligible spans and checks coverage span by span, so
    flipping whitespace-only gaps keeps coverage and gives one range per run.
  - The "ascending, apart" check lives in `_spans_of_ranges` (`door_steps.py`, line 716), for
    media only. A row's range extended by its `\n` still ends before the next row's prefix, which
    is never empty, so the ranges stay apart. Only `_describe_harness` reads `eligible_ranges`.
  - `load_receipt` compares the web and csv `spans` with the provenance before the rule applies,
    so the receipt check is unchanged.
- **Point 2.**
  - `quote_facts` (`harness_validation.py`, line 457) has no such class today. The whole view
    decodes, because masked bytes are spaces and ranges lie on UTF-8 boundaries, and `_normal`
    collapses whitespace. So "found in the whole view, in no single range" can be computed.
  - `found` is a `code` key of `host_vocabulary.json`, whose form is
    `[A-Za-z][A-Za-z0-9_]{0,29}`, and `crosses_masked` fits it.
- **Point 4.**
  - The csv provenance (`docling_comparison.py`, line 720) has no `reader`.
  - Office, web and image store `reader: "docling-comparison"`, and all four store
    `comparison_receipt_sha256`.
  - No other writer stores that key. The fallback reader's `reader: "docling"` base has no such
    key and stays `earlier_base`.
- **Point 3 for scanned pages.**
  - The worker makes a `full-page-scan:<page>` asset only on a page with no non-OCR text
    (`docling_structured_child.py`, lines 778–799). So "every other item of that page" holds only
    OCR text.
  - The receipt can tell whether a reading exists: `office.slots[]` has `picture`, `page`,
    `route` and `outcome`, which is `"read"` on the PDF.
- **ACs.** All can be checked offline with invented bases, and the AC-70 additions are counts and
  outcomes from the log.

**Blocking.**

1. **The PDF picture rule, read literally, masks the reading itself, and does not say how a reading
   is found.** In a PDF receipt two kinds of item carry `location.picture`:
   - a picture item, including `full-page-scan:<page>`, carries an integer, its slot number, set by
     `reconcile` in `docling_office_trial.py`, lines 1209–1218;
   - a text item inside a picture carries the picture item's `id`, a string, set by
     `enclosing_picture` in `docling_structured_child.py`, line 339.

   "An item whose location names a picture (`picture`) that has a reading is not eligible" matches
   the picture's own item. That masks the reading, the very text meant to stay eligible.

   **Fix.** Replace the two PDF sentences with:

   "A picture `n` has a reading when the receipt's `office.slots` holds an entry with
   `picture: n` and `outcome: "read"`. On a page whose `full-page-scan:<page>` item has such a
   reading, every other item of that page is not eligible. An item whose `location.picture` is a
   string equal to the `id` of a picture item that has such a reading is not eligible either. A
   picture item itself is never masked by this rule: its link stays masked and its reading
   eligible, as part 3 gives."

2. **Image mode masks OCR for a description as well as a transcription.** `docling_image_trial.py`
   (lines 415–424) writes an `origin: "page_model"` item for `mode: "scan"` (the transcription) and
   for `mode: "describe"` (a description). If only the description is present, the rule as written
   masks the only verbatim text of the picture.

   **Fix.** Read "when an item with `origin: "page_model"` and `mode: "scan"` exists for picture
   `n`".

**Non-blocking.**

3. Apply the whitespace rule in one place. `source_spans` already returns the web and csv `spans`
   from the receipt, so the helper can apply there to every Docling mode, and `_describe_harness`
   need not do it a second time.
4. Keep the repair's run-end excerpt out of `quote_facts`' dict. `harness_enrich.py` (line 1191)
   spreads that dict into `HARNESS_QUOTE_REFUSED`. An added key would drop the log line, and source
   text must not reach the log. Compute the excerpt where the repair text is built, from the plan
   and the hit's offset.

Verdict: two blocking defects, both of wording. Status stays `draft`.

### Answer to the reading of the live-check correction 2026-12-08

Blocking 1 and 2 are applied in point 3 as written (PDF by `office.slots[].outcome` and the picture
`id`; image by `mode: "scan"`), with AC-67 cases; notes 3 and 4 are applied in points 1 and 2 and
the scope. Status stays `draft`.

### Verifier closing check of the live-check correction 2026-12-08

Both blocking fixes and both notes are applied as given: the PDF rule by `office.slots[].outcome`
and the picture `id`, with the picture item never masked; the image rule by `mode: "scan"`; the
whitespace rule once in `source_spans`; the excerpt built in `harness_enrich` and kept out of
`quote_facts`' dict. The two new AC-67 cases can be checked. Status `ready`.

### Amendment 10, second live correction 2026-12-08

The rerun of AC-70 on the test stand found two more defects. The evidence is kept outside the repository (`summary-*.txt`). The code was read in the
test stand's working tree, and no model was run for this correction. Where this section differs
from parts 3, 4 and 8, from amendment 6 part 3, or from AC-70, this section holds.

#### F1 · The worker's process total ends every later note `model_budget`

**What happened.**
- `harness_worker._reserve` (lines 563–583) adds every attempt's and review's reservation, then
  its charge, to the module-level `PILOT_CHARGED`. The total is never reset while the process runs.
- An attempt is refused `harness_budget` when `PILOT_CHARGED + limit` would pass the ceiling. The
  ceiling is `MEMORY_OS_DSH_PILOT_CAP_USD` (the stand sets 0.20), and it is bounded by the hidden
  constant `MAX_PILOT_SPEND = .95`.
- About USD 0.10 had been charged by earlier notes. After that, every next note in the process ended
  `model_budget` / `harness_budget` within 6–7 ms with no request: the 30 s wav, the mp4 and the
  owner's recording 2. A restart cleared it.

**Which case applies.** The second case: the total is deliberate, made for the pilot.
- The per-note cap is a separate rule. Amendment 6 part 3 sets it: an epoch's settled spend on
  generation and review is at most USD 0.20 (`NOTE_LIMIT`, held in `harness_enrich`, ending
  `harness_note_budget`). That rule works.
- The worker's total was sized as a stand's ceiling for a check run. AC-45 asks for "a stand's
  pilot cap … at least its files' expected spend plus USD 0.20 for each file it runs at once …
  within the worker's 0.95".
- AC-70 then named the variable "the existing note cap, USD 0.20". That is wrong: the note cap is
  `NOTE_LIMIT`, and the variable is the ceiling for the whole process.

**The change**, for a stand that stays up:
- **Per note.** The cap stays at USD 0.20, as amendment 6 part 3 gives. It does not change.
- **Ceiling for the whole process.**
  - It exists only when the instance's launch configuration sets `MEMORY_OS_DSH_PILOT_CAP_USD`.
  - The value must be a positive decimal of at most 64 characters, as now. Any other value fails
    `harness_budget_config`, as now.
  - `MAX_PILOT_SPEND` is removed, so neither a default nor an upper bound is hidden in the code.
- **When the variable is set**, `_reserve` works as now:
  - the total since the process started is kept under `PILOT_LOCK`, and reservations and charges
    are added under that lock;
  - a reservation that would pass the ceiling is refused `harness_budget`.

  A check stand sets the variable to the room its run's guard allows.
- **When the variable is unset**, `_reserve` keeps no process total and takes no lock. It yields the
  attempt's own `_PilotBudget(limit)`. The broker's per-attempt budget and the note cap hold the
  money.

  Concurrent notes share no state. Each epoch's `settled` is local to its own call, as now.
- **The log.** It does not change: no key and no reason is added.
- **Not built here.** A daily ceiling for an instance.

#### F2 · Transcript quotes miss the entity-escaped base

**What happened.**
- A media base writes each row's text through `compact_wire._literal`: every ASCII punctuation mark
  and `·` becomes a decimal reference such as `&#44;`, `&#46;`, `&#45;` or `&#39;`.
  `speech.timeline` reads them back through `ENTITIES` and `ENTITY`.
- The model quotes plain punctuation, so N finds no match, and the quote is refused
  `harness_evidence_quote`.
- In the run, the mp4 failed `model_answer_invalid` on one attempt, and the media notes dropped
  several items. The 10-minute wav's quotes also carried `&#45;` and long runs of spaces.

Part 8 named this as an unmeasured risk. It is now measured.

**Options.**
- **(a) Give the Harness an unescaped view of the rows, and map offsets back to the base.** The view
  would no longer be the base byte for byte. Its offsets are shared today by the eligible ranges,
  reading windows, block files, chunk ranges, allowed starts and reviewers' line citations, and
  each would need the map. This is too large for the gain.
- **(b) Read the references as their characters when a quote is matched, and map back through N's
  byte spans.** N already maps every normalised character to its source bytes, so the published
  range is a range of the base as it stands. **Chosen.** The input stays the standardised Markdown
  base (product decision 365), and the base, its eligible ranges and the note format do not change.

**The rule.** N (amendment 4 part 7) gains a first step, `entities`:
- **What is decoded.** A decimal reference `&#N;` (one to four digits) whose character is ASCII
  punctuation or `·` is read as that character. These are the references `_literal` writes, taken
  from `speech.timeline.ENTITIES`. `harness_validation` imports that table. `timeline.py` does
  not change.
- **The span.** The character's span is the whole reference's bytes. So a hit never starts or ends
  inside a reference, and the published `source[a:b]` holds whole references.
- **Emphasis.** A decoded `*` or `_` is text: the emphasis step does not remove it.
- **Where it applies.**
  - `_normalise` applies the step, and so it reaches everything that uses it: `_needle`,
    `_normalised_hits`, `_local_only_hits`, review references and `quote_facts`' classes.
  - The `crosses_masked` test of the first correction reads the whole view, and it decodes the
    same references before it compares.
  - The step applies to every kind. In Markdown such a reference shows as its character, so a quote
    of the shown text is a true quote in any base.
  - **Accepted.** Inside a code span or a fenced block, a reference shows literally, yet a
    plain-punctuation quote still matches it. Transcript rows hold no code, and such references
    are rare in Docling bodies, so this is accepted.
- **The log.** `normal_steps` reports `entities` when either the quote or the matched text holds
  such a reference. `HARNESS_QUOTE_LOCATED` and `HARNESS_REVIEW_REF_RESOLVED` then carry it in
  `normalized_by`. The step-list pattern gains `entities`, and its repeat bound becomes `{0,5}`.

**Runs of spaces.**
- They are never inside an eligible range. A row's text is `canonical_text`: one space between
  words, none at either end. Its eligible range is that text plus the `\n` that ends it (first
  correction, point 1).
- Each row's masked prefix `- <a id="speech-sN"></a>[h:mm:ss.mmm](#speech-sN) ` reaches the view as
  about 50 spaces at the row's start. So the runs lie only in the masked prefixes.
- A quote that copies a row's leading spaces is located, because `_needle` strips them.
- A quote that copies the spaces between two rows crosses a masked prefix. It is refused
  `found=crosses_masked`, with the first correction's repair text.
- No change is needed for them beyond these two corrections.

#### AC changes

- **AC-67** gains these cases, offline, with invented bases and scripted models:
  - **F1, variable unset.** In one process, ten describe units run one after another, each charging
    USD 0.06. Each of them gets its attempts. None ends `harness_budget`, and the worker keeps no
    total.
  - **F1, note cap.** A unit whose scripted charges pass USD 0.20 still ends `model_budget` with
    `harness_note_budget`.
  - **F1, variable set to 0.20.** The first reservation that would pass 0.20 is refused
    `harness_budget`, as today.
  - **F1, concurrency.** Two units run in two threads with the variable set. The process total
    equals the sum of their charges.
  - **F1, value check.** A variable of `5.00` is accepted. `0`, `abc` and a 65-character value fail
    `harness_budget_config`.
  - **F2, plain punctuation.** On an invented media base whose rows hold commas, full stops,
    hyphens and apostrophes, a quote written with plain punctuation is located once.
    - Its range starts and ends on whole references.
    - Its `normalized_by` holds `entities`.
    - Decoding the references in the published `source[a:b]` gives the quote.
  - **F2, exact references.** A quote that copies the references is matched exactly, with no
    `normalized_by` step.
  - **F2, two rows.** A plain-punctuation quote across two rows is refused `found=crosses_masked`.
  - **F2, other kinds.** On a Docling text base holding a literal `&#44;`, a quote with `,` is
    located.
  - **F2, emphasis.** A decoded `&#42;&#42;` is not removed as emphasis.
  - **Runs of spaces.** On the invented media base, no eligible range holds two spaces in a row or a
    leading space.
  - **The log.** `normalized_by` values with `entities` pass the fixture's step-list pattern and the
    server's relay check.
- **AC-70.**
  - Its wording "Each file is held by the existing note cap, USD 0.20
    (`MEMORY_OS_DSH_PILOT_CAP_USD`)" is replaced by: "Each file is held by the note cap, USD 0.20
    (amendment 6, part 3). The stand's `MEMORY_OS_DSH_PILOT_CAP_USD`, if set, is the process
    ceiling, at most the room the guard allows."
  - The media files of AC-70 are run again in one process after at least USD 0.10 of earlier notes.
    The owner's recordings are run only as AC-70 already allows. Before the rerun the stand's
    launch entry sets `MEMORY_OS_DSH_PILOT_CAP_USD` to the run guard's room, at least the spend
    already charged in the process plus USD 0.20 for each file run at once, or leaves it unset. The
    orchestrator changes the launch configuration for that, and the value is
    recorded in the evidence. Its passes add:
    - no `harness_budget` while the process total is under a set ceiling, and none at all with the
      variable unset;
    - each media note publishes;
    - the located quotes with `entities` in `normalized_by` are counted per file;
    - each `harness_evidence_quote` or `crosses_masked` refusal, and each dropped item, is listed per
      file.

  The spend is estimated before the run, under the owner's limits.
- **AC-45.** Its "within the worker's 0.95" reads "within the run guard's USD 0.95", since the
  worker's bound is removed.

#### Scope and size of this correction

- **May change** (under `apps/mdfy-pipeline/`):
  - `src/memory_os/harness_worker.py`: `_reserve` and its constants (F1). The running implementer's
    list does not hold it, so F1 can be built now.
  - `src/memory_os/harness_validation.py`: `_normalise`, `normal_steps`, `_STEP_ORDER`, the import of
    `ENTITIES`, and the `crosses_masked` test (F2). The ready correction is changing this file, so F2
    is built after that implementer finishes.
  - `tests/fixtures/host_vocabulary.json`: the step-list pattern only (F2).
  - `tests/test_harness_second_live_correction.py`, with invented fixtures.
- **May change outside the module:** `apps/server/src/PipelineProcess.ts`, the `normalized_by`
  pattern (line 188), and its test.
- **Must not change:**
  - the bases, the converters, `speech/timeline.py` and `compact_wire.py`;
  - the eligible ranges, the view and the note format;
  - `harness_enrich.py` and the reason table;
  - the web app.
- **Size:**
  - F1: about 15 source lines and 80 test lines.
  - F2: about 25 source lines, 2 contract lines and 120 test lines.

Status: `draft` for one reading of this correction.

### Verifier reading of the second live correction 2026-12-08

Read: the section above, against the test stand's working tree. The files read were
`harness_worker.py` `_reserve` and its two callers (lines 1034 and 1145), `harness_validation.py`
N and `quote_facts`, `speech/timeline.py` `ENTITIES`, `apps/server/src/PipelineProcess.ts`
line 188, `tests/fixtures/host_vocabulary.json`, the module's tests, and the product folder's
the launch configuration. No model or server was run.

**Confirmed.**

- **F1.**
  - `_reserve` (lines 563–583) matches the description: a module total, `MAX_PILOT_SPEND = .95` as
    both default and upper bound, and the value check. Removing the default and the bound is
    buildable as written.
  - No test relies on 0.95. `test_harness_amendment6.py`, line 610, checks only that `_reserve(limit`
    is in the source, and that holds.
  - Every launch entry with `MEMORY_OS_DSH_PROFILE` (the earlier local stand entries and
    the local stand) sets `MEMORY_OS_DSH_PILOT_CAP_USD=0.20` explicitly, so none relies on the
    hidden default.
- **F2.**
  - `ENTITIES` is `{"&#<ord>;": char}` for `string.punctuation` plus `·`. `ENTITY` is
    `&#[0-9]{1,4};`.
  - `_normalise` already pairs each output character with its source byte span. A decoded
    reference carries the whole reference's span, so every hit, and the `crosses_masked` test over
    the whole view, starts and ends on whole references.
  - Eligible ranges hold whole row texts, so no reference straddles a range edge. `_local_only_hits`
    counts only.
  - An exact match is tried first, on `plan.view`, so a quote that copies the references gets no
    step.
  - `normalized_by` relays as the `step_list` form, today
    `(?:quotes|dashes|ellipsis|emphasis|space)(?:,…){0,4}|-`, in both the fixture and
    `PipelineProcess.ts` line 188. With six names, `{0,5}` admits every list, and the longest is 45
    characters.
  - The note readers keep byte ranges and do not re-run N, so they need no change.
- **ACs.** All AC-67 cases can be checked offline with invented bases and scripted charges.

**Blocking.**

1. **AC-70's rerun cannot pass on the stand as configured.** The local stand sets
   `MEMORY_OS_DSH_PILOT_CAP_USD=0.20`. Under F1 a set variable stays a process ceiling, so after the
   USD 0.10 of earlier notes that the rerun requires, the media notes are refused `harness_budget`
   again. That is the defect being fixed, and "each media note publishes" fails. The section says a
   check stand sets the room its guard allows, but it does not say that the stand's entry changes,
   and the launch configuration is outside the module's "May change".

   **Fix.** Add to AC-70, before "Its passes add":

   "Before the rerun the stand's launch entry sets `MEMORY_OS_DSH_PILOT_CAP_USD` to the run guard's
   room, at least the spend already charged in the process plus USD 0.20 for each file run at
   once, or leaves it unset. The orchestrator changes the launch configuration
   for that, and the value is recorded in the evidence."

**Non-blocking.**

2. AC-45 still reads "within the worker's 0.95", which no longer exists. Read it as "within the run
   guard's USD 0.95", which the same AC keeps.
3. In a code span or a fenced block of a Markdown base, a reference shows literally, not as its
   character. A plain-punctuation quote can then match it. This is harmless for transcripts, whose
   rows hold no code, and rare in Docling bodies. State it as accepted.

Verdict: one blocking defect, in AC-70. With it fixed, the section is ready to build. The front
matter stays `ready` for the build already running.

### Answer to the reading of the second live correction 2026-12-08

The blocking fix is inserted in AC-70 word for word. AC-45's bound now reads "within the run
guard's USD 0.95". Matching a reference inside a code span is stated as accepted in F2.

### Verifier closing check of the second live correction 2026-12-08

The AC-70 launch-entry sentence is in place word for word, and so are AC-45's "within the run
guard's USD 0.95" and the accepted code-span match. The second live correction is ready to build.

### Amendment 10, the window account corrected 2026-12-08

The owner's nine-page A4 PDF ended `comparison_worker_failed`. A debugger found the root cause in
`converters/docling_structured_child.py` and `converters/docling_comparison.py` (`read_worker`),
and fixed it in the module's working copy. This section records the corrected rules. Where it
differs from part 9's "The account for a window", from part 9's step 3, or from the AC that holds
`pdf-raster-reservation`, this section holds.

**The cause.**
- Docling's OCR renders a page at scale 3 once for each picture region, through
  `get_page_image(scale=3, cropbox=…)`.
- The guard charged every render after the first of a page and scale as a whole page at that scale.
  On page 1 a crop was charged about 9.0 million pixels and 36.1 MB, against a window balance of
  about 9.2 million pixels and 35.4 MB. So the next crop was refused with `pdf-raster-reservation`.
- Docling caught that refusal as a failed page, and the conversion ended `PARTIAL_SUCCESS`.
- The worker printed `conversion-partial_success`. The parent reads codes with
  `[A-Za-z0-9-]`, which rejected the underscore, so the log fell back to
  `comparison_worker_failed`.

**The account for a window, corrected.** Two things do not change: `W`, the window reservation and
its table, and the scan's slot from step 2. The second of the three rules becomes these:
- **A render counts at its output size.** For a whole page, that is the page's output at that scale.
  For a crop (`cropbox`), it is the crop's size at that scale, capped at the whole page's output.
- **Renders of one page and scale share one whole-page output.** In the current window they are
  covered by the reservation until, together, they reach one whole-page output of that page and
  scale. Only the excess is charged against the balance.
- **Outside the window, and for Pillow.** A render of a page outside the current window is charged
  in full. A Pillow `crop` is charged in full, as now.
- **At the end of each window**, the charges are refunded and the coverage per page and scale is
  cleared, as part 9 gives.

This keeps part 9's bound. The reservation holds one whole render of each page of the window at
each scale, and the renders it covers never exceed it.

**A refusal that Docling catches.**
- The guard keeps its first refusal: `pdf-raster-reservation`, `pdf-crop-limit`,
  `pdf-crop-outside-page` or `pdf-geometry-mismatch`.
- When the conversion ends, a kept refusal is raised before the conversion's status is read, even
  when Docling caught it and went on. So the attempt ends with the guard's own code. A partial
  conversion is never taken for one that held.

**How a worker failure is named.**
- The worker spells every code with hyphens. A conversion status becomes `conversion-<status>`,
  with the underscores of the status changed to hyphens (`conversion-partial-success`).
- `read_worker` reads the last line `docling-structured:<code>` with
  `[A-Za-z][A-Za-z0-9_-]{0,63}`. Its reason is `docling_` and the code in lower case, with hyphens
  changed to underscores, as in `docling_pdf_raster_reservation` and
  `docling_conversion_partial_success`.
- A worker that leaves no such line is named by how it ended:
  - killed by a signal: `comparison_worker_signal_<n>`;
  - otherwise: `comparison_worker_exit_<n>`.

  `comparison_worker_failed` is no longer given for a failed run.
- Only the sandbox check (`sandbox_apply:`) comes before the code line. The missing-module check
  (`ModuleNotFoundError`, `LocalEntryNotFoundError`, giving `comparison_runtime_unavailable`)
  applies only when the worker left no code line. So a line `worker-ModuleNotFoundError` gives
  `docling_worker_modulenotfounderror`.
- In the log, the unit still ends with `reason=docling_failed` (or its fallback reason), and the
  code goes in `docling_reason`. That key's `reason_code` form, `[a-z0-9_.-]{1,72}`, admits every
  form above. The fixture does not change.

**Measured.** The debugger's run of the fix converted the owner's PDF:
- exit 0 after 9.2 s;
- 9 pages, 65 items, 3 windows;
- peak RSS 2,932 MiB.

Part 9 expected about 2.5 GiB for A4 at `W = 3`, plus the joined reply. The figure is about 370 MiB
over that and within the gate's 4,096 MiB.
- That estimate was fitted on text pages, which have no OCR crops. A page with many pictures adds
  crop renders and OCR work, up to the reservation the estimate already assumes.
- The final part 9 gate, on A4 text PDFs, does not change. The picture-heavy case is checked by its
  own AC below.

#### AC changes

- **AC-67** gains these cases. The debugger's `tests/test_docling_owner_pdf_a10.py` holds 11 tests on
  invented PDFs and accounts, and no model is called:
  - **The worker's code, in 7 cases.** Each runs without the worker, with a scripted process.
    - A last line `conversion-partial-success` and one `conversion-partial_success` both give
      `docling_conversion_partial_success`.
    - `pdf-raster-reservation` gives `docling_pdf_raster_reservation`.
    - `worker-KeyError`, after a line of noise, gives `docling_worker_keyerror`.
    - Signals 9 and 11, with no code line, give `comparison_worker_signal_9` and
      `comparison_worker_signal_11`.
    - Exit 3 with no code gives `comparison_worker_exit_3`.
    - Every result fits the fixture's `reason_code` form, the form of `docling_reason`.
  - **Several pictures on one page.** An invented four-page A4 PDF has three pictures on page 1.
    - It is admitted with `window_pages` 3 and `windows` 2.
    - Under the window guard, the real worker converts it, with picture items on page 1 and items
      on pages 1 to 4.
  - **A refusal Docling catches.** On a one-page version with no balance left, the crops are
    refused. The worker exits 1, and its last line is `docling-structured:pdf-raster-reservation`.
  - **The account, in 2 cases**, on the guard alone:
    - The test at line 181: a render outside the current window is charged in full, with no
      coverage. The window's charges are refunded at its end. A render past the balance is
      refused, with `pdf-raster-reservation` kept as the guard's error. This covers the refusal
      past the balance.
    - The test at line 196: crops of one page and scale are covered up to one whole-page output, and
      only the excess is charged. Each scale has its own cover, and a repeated whole page is charged
      in full.
  - The two worker tests need the pinned local Docling interpreter, and the seven code-reading
    cases need the macOS sandbox binary. Each skips without it. The evidence records that all nine
    ran, not skipped.
- **Part 9's AC** keeps its clause that crops passing the balance in one window fail. That failure
  now reaches the log as `docling_reason=docling_pdf_raster_reservation`.
- **AC-70.**
  - The owner's PDF converts, with no `comparison_worker_failed`. Its evidence records the counts
    only: pages, items, windows, the duration and the peak RSS.
  - No unit of the run logs `comparison_worker_failed`.

#### Scope and size of this correction

- **May change** (under `apps/mdfy-pipeline/`):
  - `src/memory_os/converters/docling_structured_child.py`: the guard's account, the kept refusal
    and the status spelling;
  - `src/memory_os/converters/docling_comparison.py`: `read_worker`'s reading of the code;
  - `tests/test_docling_owner_pdf_a10.py`.
- **Must not change:**
  - `W` and the reservation;
  - the final part 9 gate;
  - the fixture and the log keys;
  - the server and the web app.
- **Size:** as built, about 60 source lines and the 11 tests.

Status: `draft` for one reading of this correction.

### Verifier reading of the window account correction 2026-12-08

Read: the section above, against the other copy's code. The code read was `RasterGuard`,
`guard_pdf_rasters`' `bounded_render` and `bounded_crop`, and `convert_document` in
`docling_structured_child.py` (lines 1022–1040 and 1270–1386), `read_worker` in
`docling_comparison.py` (lines 134–185), `pdf_geometry`'s account, the fixture and
`tests/test_docling_owner_pdf_a10.py`. No model or server was run.

**Confirmed.**

- **The bound holds.** `pdf_geometry` reserves, for each page of the window, `2 × output` at each
  of the scales 1, 2 and 3. `bounded_render`'s `whole` is that same figure, and a crop counts at
  most `whole`. `uncovered` returns `max(0, used + output − max(whole, used))`. So the covered
  renders of a page and scale sum to at most `whole`, and every render past that is charged in
  full. Because the window's pages are consecutive, their covered renders stay within the retained
  part of the reservation. The transient is covered by the reserved peak, since renders run one at
  a time in `RENDER_LANE`. `end_window` refunds and clears the coverage, and a page outside the
  window is charged its whole output.
- **The kept refusal cannot hide a success.**
  - `refuse` keeps the first error under the lock, and `convert_document` raises it right after
    each `convert`, before the status is read.
  - The worker itself catches no `WorkerError`. Its one handler takes `ValueError`, and
    `WorkerError` derives from `Exception`. So a refusal outside Docling's pipeline reaches `main`
    directly, and a refusal Docling caught ends the attempt at that window.
  - The only failure it can stand in front of is a second failure in the same window. The refusal
    is then a true cause, and no attempt with a refusal ends `ready`.
- **The reason forms pass.**
  - `read_worker` takes `[A-Za-z][A-Za-z0-9_-]{0,63}` and prefixes `docling_`, which gives at most
    72 characters in lower case. `comparison_worker_signal_<n>` and `comparison_worker_exit_<n>`
    are short.
  - All of them fit `reason_code` (`[a-z0-9_.-]{1,72}`), the form of `docling_reason` in the fixture
    and in `PipelineProcess.ts` (line 162).
- **ACs.** All can be checked. The two account tests that the section lists as "still to add"
  already exist (lines 181 and 196).

**Non-blocking.**

1. Update the AC-67 count to 11 tests and drop "Still to add". Either add the crafted window whose
   excess past one whole-page output exceeds the balance, or say that line 181's refusal covers it.
2. "The sandbox and runtime reasons keep their checks, which come first" is not what the code does.
   Only the sandbox check comes first. The runtime check (`ModuleNotFoundError`) applies only when
   no code line exists, as before, so a worker's `worker-ModuleNotFoundError` line gives
   `docling_worker_modulenotfounderror`. Correct the sentence to match the code.
3. The seven code-reading cases skip without the macOS sandbox binary. The evidence records that
   they ran, as it already does for the two worker tests.

Verdict: correct and ready to build as built. No blocking defect.

### Answer to the reading of the window account correction 2026-12-08

All three notes are applied: AC-67 counts 11 tests and cites lines 181 and 196, with line 181
covering the refusal past the balance; the sentence on reason checks now matches the code; and the
evidence records that the seven code-reading cases ran.

### Amendment 11, the Harness on the deployed instance 2026-12-08

**Status of this section: `ready`** (Verifier closing check of 2026-12-08, below). Building it still
needs the owner's word, and the switch of part 8 also needs his answers to questions 1 and 2. The front
matter stays `ready` because the builds of amendment 10 rely on it.

The owner's decisions it carries out (product records, `docs/decisions/`):
- **Product decision 368** (2026-12-08). The deployed instance (layer `owner`) runs on cloud
  models. Enrich runs on the Harness on DeepSeek V4.1 Flash, on the same path as the local test stand: every file becomes Markdown through Docling, and the Harness writes the note (product decision 365). The
  instance switches to the code. His natural-layer text, transcripts included, goes to
  Flash for Enrich. This is his word for that recipient in this instance. Notes made before the
  switch keep their earlier Enrich until he asks for a re-run.
- **Product decision 352** (2026-12-07). In this instance both Harness jobs may send his files' text to
  `deepseek/deepseek-v4.1-flash` through OpenRouter, with the provider allowlist Wafer, then
  DeepInfra. It said that the switch waits until the Harness path passes its acceptance, and
  amendment 10 is accepted on the test stand.
- **Product decision 353** (2026-12-07). The Harness agent's code runs in the verified Docker container on our
  stands.
- **Product decision 354** (2026-12-07). The package version and the image digest stay pinned. An update is its
  own task.
- **Product decisions 335, 336, 341 and 343.** These set up the instance and its egress: a separate
  instance outside every repository, records with counts only, search on Qwen3, pictures and
  extraction on Flash through Wafer, then DeepInfra.
- **Product decision 364** (2026-12-08). The synthetic test stand takes any file to Flash. Its consent covers
  only that stand. This amendment rests on product decisions 352 and 368, not on product decision 364.

The project's data rules (`AGENTS.md`, "Data") hold throughout. Records and reports of tthe deployed
instance carry counts only. An agent reads its content only on the owner's word. A private
recording's transcript goes to a model only with his recorded consent for that recipient. Product decision 368
gives that consent for Flash in this instance, for Enrich.

**What this amendment does.**
- The Harness profile names the instance's layer. `MEMORY_OS_DSH_PROFILE=owner` runs the Harness
  on an instance whose models file says `layer = "owner"`, and only under that file's egress rules.
  The `customer` layer stays refused.
- Media on the owner's instance goes to the Harness under transcript consent, as on the stand.
- Before the first request of a process, the host checks that the verified container is the one
  that will run (product decision 353), and refuses otherwise. Every later Docker call of the
  Harness goes to the endpoint that check verified.
- Under the `owner` profile the process ceiling must be set, and it is kept per UTC day.
- The rest of the Harness does not change: its checks, budgets per attempt and per note, prompts,
  the pinned route and image, the note format and amendment 10's conversion rules.

It also describes the instance's switch exactly: the launch entry, the models file, the web build
and the backup. These are the orchestrator's to change; the build does not touch them.

#### What was checked in the code and the configuration

The code was read at `apps/mdfy-pipeline/` in the other working copy and in the main one. **Line numbers are the main copy's**, read again on
2026-12-08 after SPEC-091's change to the main copy's `model_config.py` (16:15). Each is given with its
function's name, which is the reference that holds if a line moves. `harness_enrich.py`,
`harness_worker.py`, `harness_validation.py`, `door.py` and `door_store.py` are byte-identical in the
two copies. `door_steps.py`, `model_config.py` and the Docling converters differ. No model, server
or stand was run.

**The main copy is moving.** Two builds by other sessions changed the main copy while this section was
written:
- SPEC-092's build (the Models page of product decision 368, "The build is made in the main copy's
  code") changed `door_steps.py` and `model_config.py`:
  - the media test moved into `model_config.harness_media_allowed(eff)` (line 1673), still "file
    mode and layer `synthetic`";
  - `describe` now takes the Harness branch when `model_config.describe_routes(eff, os.environ)`
    (line 1679) answers `harness` for the item's stage. Text is `harness` whenever
    `MEMORY_OS_DSH_PROFILE` is present. Media is `harness` when it is present and
    `harness_media_allowed` holds.
- SPEC-091's build, still in progress, adds the `answer` job to `model_config.py` (`ANSWER_JOB`,
  line 35, and its branches). This amendment depends on none of it. AC-79's baseline keeps that
  change apart from this build's.

SPEC-092 says the function is "the one place of this test" and that this amendment widens it. Copy
A has neither function. So this amendment is built in the code, on SPEC-092's build (see the
scope).

**The block.**
- `harness_enrich.authorize` (lines 260–294) raises `egress_not_allowed` / `profile_refused` unless
  the profile is `synthetic`, the models file is in file mode, its layer is `synthetic` and a
  policy exists (line 266). Every later check is per job and per digest:
  - the job is configured;
  - its provider's address is `https://openrouter.ai/api/v1`, the provider is `cloud` and forwards
    nowhere, the model is Flash, the request equals `ROUTE`, there is one `use`, and the egress is
    `listed` or `all`;
  - `policy.decide(provider, "text", model, digest)` allows the digest with no page limit, or for
    media `policy.transcript_consent`;
  - a key exists.
- `door_steps.describe` (line 835) reads the profile (line 837) and takes the Harness branch when
  `describe_routes` (line 838) answers `harness` for the item's stage: text whenever the profile is
  present, media only when `harness_media_allowed` also finds a file-mode instance of layer
  `synthetic`. Otherwise media keeps the speech guide.
- `door_steps._harness_media` (lines 689–691) has had no caller in the module's code since SPEC-092.
  Two earlier tests call it (`test_harness_amendment10.py` line 219, `test_model_config_page.py`
  line 121).
- `_describe_harness` (lines 743–832) calls `authorize` once (line 753), inside an inner `try`
  (lines 752–759). That `try` turns every refusal of a media item into `skipped /
  speech_text_not_authorized`, and keeps the refusal's `reason` and `harness_reason` in
  `HARNESS_NOT_PUBLISHED`. Any other `HarnessFailure` reaches the outer handler (lines 819–822). It
  ends `skipped` when its reason is `egress_not_allowed`, `model_not_configured` or
  `no_eligible_text`, and `failed` otherwise.
- The host accepts a skipped media description only with `model_not_configured` or
  `speech_text_not_authorized` (the main copy's server, `PipelineResult.ts` line 259).
- Amendment 10's conversion rules hang on the same variable, not on the layer: "only Docling"
  (`door_steps.py` lines 374 and 463), `docling_route.earlier_describe`
  (`converters/docling_route.py` line 139), and part 10's unchecked ownership
  (`converters/docling_comparison.py` line 926). So an `owner` profile gets the stand's conversion
  path without a change.
- The Docling trial gates that test `policy.layer != "synthetic"` apply to trial-listed digests
  only: `_compare_docling` (`door_steps.py` lines 194 and 204), `docling_image_trial.trial_allowed`
  (line 157) and `docling_media_trial.trial_allowed` (line 48). The default route skips them
  (`docling_route.decide`, `door_steps.py` line 367). None of the owner's digests is trial-listed.

**What already fails closed on a layer other than `synthetic`.**
- `Diagnostics`' writer `Keeper` (`harness_enrich.py` lines 903–925) writes restricted diagnostics
  only on the synthetic layer, and sets `reason = "layer"` on any other (line 918).
- Every Harness log line carries counts, codes, digests and identifiers. `quote_facts` and the
  literal facts carry classes and counts, never the value or the quote (`harness_validation.py`
  lines 117–122 and 478–486). AC-6 already requires that no stored or relayed event holds a source
  excerpt, a prompt or a key.

**The models configuration (`model_config.py`).**
- `LAYERS = ("synthetic", "owner", "customer")` (line 55).
- An egress rule that names `owner` must carry `models` and `recorded` (shape check, lines 676–681).
  `recorded` holds at most 200 characters, or the rule is refused `egress_rule_invalid` (line 731).
- On the `customer` layer any cloud provider is refused `customer_layer_cloud`, and so is a rule
  that names `customer` to a cloud provider (lines 892–905).
- `Policy.decide` (line 1530) and `Policy.transcript_consent` (line 1551) match a rule by provider,
  the instance's layer, the material and the model (`_rule_could_match`, line 789).
- A configured cloud job that no rule could match makes the file invalid, `job_without_egress`
  (`_job_egress_errors`, line 1072). `config check --json` exits 2 with `valid: false`, and lists
  the reason with its path in `errors`.

**The worker and its container.**
- Every request of either Harness job leaves from a container of the pinned image
  `sha256:34e5d137…` (`harness_worker.IMAGE`, line 23), run with `--pull never` and
  `--platform linux/arm64` (`_container`, line 998). The code has no other path.
- The generation worker runs with `--network none`, a read-only root, `--cap-drop ALL`,
  `no-new-privileges`, 1 GB of memory and 100 processes. It has a 64 MB `/work` and a `noexec`
  `/tmp`, runs as user 1000, and mounts the view and the broker socket read-only
  (lines 1072–1080).
- The broker and the review run in the trusted container of the same image (`_trusted`,
  line 1004). This is the configuration the product session's Harness trial verified, and product decision 353 accepted.
- Each generation attempt logs `HARNESS_WORKER_VIEW_VERIFIED` after the worker attested the view
  it read (line 1111).
- `_reserve` (lines 562–583) keeps the process total under `PILOT_LOCK` only when
  `MEMORY_OS_DSH_PILOT_CAP_USD` is set. Unset, it keeps none (amendment 10, second live
  correction, F1).
- Every `docker` child inherits the process's environment and Docker's current context: `_Pipe`
  (line 816, `Popen` at line 819) and `_cleanup` (lines 895–901) pass no `env`. `_run` and
  `_remove_container` go through them. `_docker` (line 888) finds `docker` on `PATH`, or raises
  `harness_runtime_unavailable`.
- On a Mac with Docker Desktop, `docker image inspect` of the pinned ID gives that ID, `Os` `linux` and
  `Architecture` `arm64`. `docker context inspect` gives a `unix://` endpoint (the context
  `desktop-linux`).

**The instance's models file, by its config check only** (run from the main copy's module folder; key
parts of the rows were not printed):
- The layer is `owner`. Seven jobs are configured, six of them cloud.
- `read_pages`, `enrich_text`, `summarize_speech` (the same as `enrich_text`) and `extract_graph`
  run on Flash with the order Wafer, then DeepInfra, and no fallback.
- `embed` and `rerank` run on Qwen3. `recognize_speech` runs on local whisper.
- `harness_generate`, `harness_review` and `extract_graph_harness` are not configured.
- Three egress rules, all `sources = "all"` and layer `owner`, each with `recorded`:
  - search, to Qwen3;
  - `pages`, to Flash;
  - `text` and `transcripts`, to Flash, recorded as product decisions 343 and 368.

  So the rule the Harness jobs need already exists, and only the two jobs are missing.
- An invented `owner`-layer models file was checked: the two Harness jobs as on the test stand,
  this rule and a key reference to an unset variable. It passed every shape and egress check; its
  only error was the missing key. So the two jobs are valid on the owner layer as the
  configuration stands.

**The switch of code.**
- The deployed instance now runs from an earlier copy of the server, whose notes store is schema 7. The
  main copy's store is schema 8 (`door_store.SCHEMA_VERSION`, line 21, migration `_migrate_to_8`,
  line 210).
- The main copy refuses a store newer than its own, so the first start on the main copy migrates the
  instance's store one way. Going back to the graph copy afterwards needs the backup of part 8.
- `door.start` (line 176) resumes only waiting units (`DUE`). A done, skipped or failed unit is not run again,
  and no start, configuration change or route change queues one.

**The launch entries** of the deployed instance and the local stand (the launch configuration) were read and not changed. Part 8 gives the instance entry's new form.

#### 1 · The profile names the layer

`authorize`'s first check becomes:
- the profile is `synthetic` or `owner`;
- the models file is in file mode and has a policy;
- its layer (`roles.effective.layer`) equals the profile.

Anything else is refused `egress_not_allowed` / `profile_refused` before any job is read, as now. So:
- `MEMORY_OS_DSH_PROFILE=owner` on a `synthetic` file, and `synthetic` on an `owner` file, are both
  refused.
- No profile names `customer`. `MEMORY_OS_DSH_PROFILE=customer`, any unknown value and an empty
  value are refused `profile_refused`. A customer-layer models file cannot name a cloud provider at
  all (`customer_layer_cloud`). Both refusals stand on their own.

Every later check of `authorize` is unchanged, in the same order and for both profiles: the job,
the route, the digest's rule, transcript consent for media, the key.
- On the owner layer the rule that admits an item is one of the models file's own rules naming
  `owner`, the Harness provider, Flash among its `models`, the item's material, and
  `sources = "all"` or `listed` with the digest listed and no page limit.
- The models file already requires `models` and `recorded` on every such rule, so a rule cannot
  admit the owner's text without naming the model and the consent.

`Keys` gains `layer`, the layer `authorize` admitted. `run` adds `layer` to `HARNESS_HANDOFF_VERIFIED`
beside `kind`, `reader` and `egress`. A `keys` without the attribute logs `-`. `layer` is an existing
code key of the relay and the fixture, so the server needs no change.

The module's docstring ("the fictional, digest-listed Harness describe profile") is corrected to
name both profiles.

#### 2 · Nothing defaults to sending

The Harness sends nothing unless every one of these holds. Each refusal is made before any
container starts or any request is made. Every refusal but the first row is logged as
`HARNESS_NOT_PUBLISHED` with its `reason` and `harness_reason`.

| Missing | Result | `harness_reason` |
|---|---|---|
| `MEMORY_OS_DSH_PROFILE` unset | The Harness is not run. Describe takes the earlier route, which on this instance has no `enrich_text` after the switch, so `skipped / model_not_configured` | - |
| Profile and layer differ, or the profile is unknown | `skipped / egress_not_allowed` | `profile_refused` |
| A job is missing or not configured | `skipped / model_not_configured` | the job's name |
| The route is not the pinned one | `skipped / egress_not_allowed` | `route_refused` |
| No rule for `text` admits the digest, or the rule limits pages | `skipped / egress_not_allowed` | `source_refused` |
| Media: no rule for `transcripts` admits the digest | `skipped / speech_text_not_authorized` | `source_refused` (in the log line) |
| No key | `skipped / model_not_configured` | the job's name |
| Owner profile: `MEMORY_OS_DSH_PILOT_CAP_USD` unset (part 5) | `skipped / model_not_configured` | `pilot_cap_unset` |
| The container check refused (part 4) | `skipped / model_not_configured` | `sandbox_unverified` |

The rows from "Profile and layer differ" to "No key" are `authorize`'s refusals. The last two are
`preflight`'s (parts 4 and 5), which runs after `authorize` and checks the ceiling first, then the
container.

**For a media item** every refusal of `authorize` ends `skipped / speech_text_not_authorized`,
whichever row caused it. Its `reason` and `harness_reason` are kept in `HARNESS_NOT_PUBLISHED`
(`_describe_harness`, lines 752–759, unchanged). The rows `pilot_cap_unset` and `sandbox_unverified`
hold for media as for text, because `preflight` runs after that inner `try`, and its
`HarnessFailure` reaches the outer handler (lines 819–822). The host accepts both results for
media.

A models file whose Harness job has no rule that could match it is refused earlier, by the
configuration. The file is invalid as a whole (`job_without_egress`, line 1072): `config check`
exits 2, the instance refuses to start (`invalid_model_config`, `cli.py` line 78), and no describe
runs on it. A text rule does not admit media: media needs
a `transcripts` rule, as amendment 10 part 4 gives. Without a rule there is no run, on either profile.

#### 3 · Media on the deployed instance

The media test takes the profile, as an optional argument:
`model_config.harness_media_allowed(eff, profile=None)` answers yes when the models file is in file
mode and either:
- its layer is `synthetic`, whatever the profile, as now; or
- its layer is `owner` and the profile is exactly `owner`.

`describe_routes` passes `environ.get("MEMORY_OS_DSH_PROFILE")`, and asks only when the profile is
present, as now. `describe` takes its route only from `describe_routes`, so the Models page of
SPEC-092 shows media on the Harness under `owner` exactly when `describe` sends it there. The
function's docstring is corrected to say so.

`door_steps._harness_media` is not changed. It has no caller in the module's code, and it keeps its
answer without a profile (`synthetic` yes, any other layer no). So its two earlier tests pass
unchanged.

The synthetic layer keeps its present answer on purpose. SPEC-092's route matrix
(`test_model_config_page.py`, `matrix()`) expects media `harness` on a synthetic file under every
present profile, `""` included. There `authorize` refuses the mismatched profile, and the item ends
`skipped / speech_text_not_authorized` with nothing sent. Requiring "layer equals profile" on the
synthetic layer too would change that test and send such media to the speech guide. Neither is
this amendment's purpose.

Under `owner`, media goes to the Harness exactly as amendment 10 part 4 and its corrections give:
- the stored whisper base's transcript rows are the input;
- transcript consent is checked for both jobs;
- the note leaves out the speech header keys;
- the speech guide and `summarize_speech` are not run.

On an owner file under any profile but `owner` (`synthetic`, `""`, `Owner`, unknown values), media
keeps the speech guide, as now. There `authorize` would refuse every other item. On a synthetic file
under a profile other than `synthetic`, `owner` included, media takes the Harness branch as now,
`authorize` refuses it `profile_refused`, and it ends `skipped / speech_text_not_authorized` with no
`docker` call.

Product decision 368 is the recorded consent for this recipient: every recording in this instance, to Flash, for
Enrich. The graph reads a Harness media note as `text` material (amendment 10 part 4). In tthe deployed
instance that rule also names `transcripts`, the extraction consent of product decision 343. Search reads it
under product decision 336.

#### 4 · The verified container (product decisions 353 and 354)

**What makes the run the verified one.** Three things, all already true and kept so:
- `harness_worker` has one way to run: Docker, with the pinned image ID and the flags read above.
- The image is addressed by its content ID with `--pull never`, so no other image can answer to it.
- The flags are the ones that trial verified.

This amendment adds a check that this is what will run, and a test that freezes the flags.

**The check.** `harness_worker.sandbox_checked()` runs once a process, on the first item that
passes `authorize`, before the item's base is read and before any container starts. Under both
profiles it checks three things, each Docker call with a 4 s timeout:
1. `docker` is found on `PATH`.
2. The Docker endpoint is local. `docker context inspect` (JSON), run in the process's environment,
   gives an `Endpoints.docker.Host` that starts with `unix://`. When `DOCKER_HOST` is set, it starts
   with `unix://` and equals that host. This host is the **verified endpoint `E`**.
3. `docker image inspect <IMAGE>` (JSON), run in the pinned environment below, so at `E`, gives
   `Id` equal to `<IMAGE>`, `Os` `linux` and `Architecture` `arm64`.
   - Exit non-zero with standard output `[]`: the image is missing.
   - Exit non-zero with any other output, or output that is not JSON: the daemon did not answer.

No container is started by the check, and no source byte is involved.

A success is kept for the process, with `E`. A refusal is not kept, so the next item checks again.
A lock (`SANDBOX_LOCK`) is held across the whole check. Concurrent describe threads therefore wait
for one check, and a success is logged once.

The check logs `HARNESS_SANDBOX_CHECKED` once a success, and on every refusal, with:
- `outcome`: `verified` or `refused`;
- `check`: `-`, or one of `docker_missing`, `context_not_local`, `docker_unavailable`,
  `image_missing`, `image_mismatch`, `docker_timeout`;
- `layer`.

All three are existing code keys, and every `check` value is a fixed code. `preflight` raises
`HarnessFailure("model_not_configured", "sandbox_unverified")` on a refusal. It is called in
`_describe_harness` outside the inner `try` that maps media refusals, so the failure reaches the
outer handler. The item, of any kind, media included, ends `skipped / model_not_configured` with
`harness_reason=sandbox_unverified`, and nothing is sent. The host accepts that result for every
kind.

**The pinned endpoint.** `sandbox_checked` keeps `E`. Every `docker` child of `harness_worker` runs
with an environment that is `os.environ` without `DOCKER_CONTEXT`, plus `DOCKER_HOST=E`. That
covers `_Pipe` and `_cleanup`, and so `_run` and `_remove_container`. `DOCKER_HOST` takes precedence
over the configured context, so a later `docker context use` in any shell cannot move a run to
another endpoint. When no endpoint is verified in the process, `generate` and `review` raise
`harness_runtime_unavailable` before any `docker` call, as a missing `docker` does now. The
container flags do not change.

On the deployed instance the launch entry also unsets `DOCKER_HOST` and `DOCKER_CONTEXT` (part 8), so
`E` is the socket of Docker's current context at the check (`desktop-linux` under Docker Desktop).

**The frozen flags.** A test captures the arguments that `generate` and `review` pass to a scripted
`docker`, and compares them with the verified list:
- the image ID, `--pull never`, the platform;
- `--read-only`, `--cap-drop ALL`, `no-new-privileges`, `--memory 1g`, `--pids-limit 100`,
  `--log-driver none`;
- for the worker: `--network none`, user `1000:1000`, the two tmpfs mounts with their options, the
  read-only view and socket mounts;
- for the setup container: `--network none`;
- for the broker and the review: the trusted mounts.

A change of any of them fails the test. Such a change needs a new isolation check (product decision 353) and,
for the image, a pin task (product decision 354).

**What the run shows.**
- In each process: `HARNESS_SANDBOX_CHECKED outcome=verified` before the first
  `HARNESS_HANDOFF_VERIFIED`.
- In each generation attempt: `HARNESS_BROKER_READY` and `HARNESS_WORKER_VIEW_VERIFIED`.
- An attempt that started no worker has no such lines, and it sent nothing, because generation
  requests leave only through the worker's broker.
- After SPEC-093 is built, text also leaves through the structure carrier, before any attempt. The
  evidence of what was sent then also includes `STRUCTURE_CALL_FINISHED` and
  `HARNESS_MODEL_REQUEST role=structure`.

**Tests that drive `_describe_harness` with scripted workers.** One shared test fixture answers the
check `verified`, with an invented `unix://` endpoint as `E`, unless a test asks for the real check.
So the earlier amendments' tests, including those that call `generate` and `review` directly, do not
depend on Docker. The tests of this amendment run the check against a scripted `docker` for every
refusal, and once against the real Docker when the image is present. That case skips without the
image, and the evidence records that it ran.

#### 5 · The spend

- **Per attempt and per note.** Unchanged: USD 0.10 an attempt and USD 0.20 a note (amendment 6,
  part 3). An epoch that reaches the note cap ends `model_budget` / `harness_note_budget`.
- **The process ceiling must be set under `owner`.** With the profile `owner` and
  `MEMORY_OS_DSH_PILOT_CAP_USD` unset, the item ends `skipped / model_not_configured`, with
  `harness_reason=pilot_cap_unset`, before any container starts. An invalid value ends
  `harness_budget_config`, as now. Under `synthetic` the variable stays optional (F1).
- **How `_reserve` learns the profile.** It reads `MEMORY_OS_DSH_PROFILE` from the environment, as it
  reads the ceiling. Under `owner`, `_reserve` itself refuses an unset ceiling with
  `harness_budget_config`, as a second check behind `preflight`. The epoch then ends `model_budget`
  / `harness_budget_config`, as an invalid value does now.
- **Kept per UTC day under `owner`.** When the profile is `owner`, `_reserve` keeps the total with
  the UTC date of its first reservation.
  - The first reservation after 00:00 UTC starts a new day's total from zero.
  - A reservation settles into the day it was reserved in. If that day has passed, its settlement
    is dropped and does not touch the new day's total.
  - Under `synthetic` the total stays the process total, as F1 gives.
- **When the day's ceiling is reached**, the attempt is refused `harness_budget`, and the epoch ends
  `model_budget` / `harness_budget`, as now. Such an item is not run again automatically. The owner
  starts it again after the day turns, or the ceiling is raised on his word.
- **A restart** starts the day's total from zero, because the total lives in the process. The
  instance is started only from its launch entry, and every start logs `STORE_OPENED`. A total
  kept across restarts is a later change.
- **What the ceiling counts.** Generation, review and the structure calls of the Harness. `read_pages`, search's
  embeddings and the graph's extraction are not counted, and have no ceiling here.
- **Proposed value: `MEMORY_OS_DSH_PILOT_CAP_USD=2.00`**, that is USD 2.00 a day for Harness Enrich
  in this instance. This is the daily figure put to the owner.
  - From the receipts of amendments 6 to 10: a short file costs about USD 0.012 and a long one about
    0.06. That is about 150 short or about 30 long notes a day.
  - At least 10 notes at the USD 0.20 cap.
  - A first batch larger than that is spread over days, as the "again" of the items the ceiling
    stopped.

#### 6 · What the log holds on the owner layer

- The same lines as on the synthetic layer. Every fact is a count, a code, a digest, an identifier,
  a byte range or a USD figure. No line holds:
  - source text, a quote, a claim's value, a title or a heading label;
  - a prompt, a file name, a path inside the instance, or a key.

  This is the existing rule of AC-6 and of amendment 4, parts 6 and 7. This amendment adds no key
  that can carry text.
- Restricted diagnostics are not written. `Diagnostics` refuses every layer but `synthetic`, so no
  `diagnostics/harness` folder appears in the instance's data folder.
- New facts:
  - `layer` on `HARNESS_HANDOFF_VERIFIED`;
  - `HARNESS_SANDBOX_CHECKED` with `outcome`, `check` and `layer`;
  - `pilot_cap_unset` and `sandbox_unverified` as `harness_reason` values. Both fit the
    `reason_code` form.

  The fixture and the server do not change.
- Records about the instance, and the evidence of AC-80, carry counts, codes and the digests of
  invented files only.

#### 7 · Notes made before the switch

- **They stay as they are.** A note the earlier Enrich wrote keeps its body, its digest and its
  route. Nothing queues a describe unit for it: not the switch of code, not the new models file,
  not the first start on the main copy. `door.start` resumes only units that are waiting.
- **A unit that is waiting at the switch** has no note from the earlier Enrich yet. It is
  described by the new route when it runs. Their count is `STORE_OPENED due=` at the first start,
  and it is recorded.
- **A re-run on the owner's word.**
  - A full start (`again`, step `full`) converts the file through Docling and describes it with the
    Harness.
  - A describe-only re-run of a switched kind whose base an earlier reader stored ends
    `skipped / section_map_unavailable`, `harness_reason=earlier_base`, as amendment 10 part 3 gives.
  - A describe-only re-run of `text` works, since a text base is the same on either path.
- **New files take the stand's path** (product decision 368, "the same path as his test stand"):
  - every switched kind is converted by Docling only;
  - a file Docling refuses ends `failed` with `docling_held`, `docling_failed`, `docling_timeout` or
    `docling_unavailable`, and has no note (amendment 10, part 7);
  - a base whose body passes 64 KiB ends `failed / section_map_limit` with
    `harness_reason=pilot_source_limit` and keeps the Markdown note its conversion wrote. It is
    described after next slice 3 of amendment 10.

#### 8 · The instance's switch (the orchestrator's change)

The build changes none of this. The orchestrator makes the switch after the build of parts 1 to 6
is accepted offline in the main copy, and after the owner's answers to questions 1 and 2.
The steps run in this order.

1. **Record the state before.** The evidence keeps:
   - the config check's `config_sha256` and its job rows, with no key part;
   - the count of items;
   - one SHA-256 of the sorted list of `(item_id, note_sha256)` pairs.

   The pairs are read with `sqlite3 -readonly`, selecting only those two columns from the
   instance's notes database. No other column and no note is read.
2. **Stop** the deployed instance.
3. **Back up.** Copy `<the instance folder>/data` and `.../graph` with `cp -pR` to
   `<the instance folder>/backup-before-a11-2026-12-08/`, under `umask 077`. Nothing in them
   is opened. This backup is the only way back to the graph copy once the store is schema 8.
4. **Change the models file** (`<the instance folder>/data/models.toml`, mode 600). The
   providers, search, `read_pages`, `recognize_speech`, `extract_graph`, the search rule and the
   pages rule do not change.
   - Add exactly these two jobs. They are the test stand's, with its listed prices:
     ```toml
     [jobs.harness_generate]
     use = ["openrouter:deepseek/deepseek-v4.1-flash"]
     [jobs.harness_generate.request]
     provider = { order = ["Wafer", "DeepInfra"], allow_fallbacks = true }
     [jobs.harness_generate.listed_prices]
     wafer = { input = 0.19, output = 0.65, listed_on = "2026-12-07" }
     deepinfra = { input = 0.21, output = 0.63, listed_on = "2026-12-07" }
     [jobs.harness_review]
     use = ["openrouter:deepseek/deepseek-v4.1-flash"]
     [jobs.harness_review.request]
     provider = { order = ["Wafer", "DeepInfra"], allow_fallbacks = true }
     ```
   - Remove `[jobs.enrich_text]` and `[jobs.summarize_speech]`, with their request tables. Under
     the profile neither runs, and keeping them would show the owner a stage that does not run.
   - In the rule for `text` and `transcripts` to Flash, change only `recorded`. Its new value keeps
     the present mention of product decisions 343 and 368, in the form the file already uses for
     them, adds product decision 352 (2026-12-07) in the same form, and says in words that both
     Harness jobs (Enrich) may send text and transcripts to Flash. The value stays within 200
     characters, or the rule is refused `egress_rule_invalid`.
   - Run `uv run --locked --offline python -B -m memory_os.cli config check --config <file>` from
     the main copy's module folder. Exit 0 is expected, and the rows should show:
     - `harness_generate` and `harness_review` on Flash, `egress: all`;
     - their provider `openrouter` at the cloud endpoint `https://openrouter.ai/api/v1`, with no
       `forwards_to`, since `authorize` refuses any other (`route_refused`);
     - `enrich_text` and `summarize_speech` not configured;
     - every other row as before.
   - **If the check does not exit 0, or a row differs**, stop. Put the earlier `models.toml` back
     from the backup of step 3, with its mode 600, before any start. The instance is then started
     from its earlier entry, and the cause is recorded. For example, a job left with
     `same_as = "enrich_text"` is refused `same_as_invalid` once `enrich_text` is removed.
5. **Build the web app** from `apps/web`, as the test stand's `web-dist-a10` was
   built, into a folder outside the repository. The folder holds code
   only and belongs to the instance alone. A later rebuild of the test stand does not change it.
6. **Replace the launch entry** of the deployed instance. `port`, `url` and `autoPort: false` are unchanged,
   and so are the name and `runtimeExecutable` `/bin/bash`. `runtimeArgs` becomes `["-c", <line>]`,
   with this line:
   ```sh
   cd <the working copy>/apps/server && export PATH="<the Node bin folder>:<the usual system bin folders>" && unset OPENAI_API_KEY OPENROUTER_API_KEY LOCAL_QWEN_API_KEY KOS_MODELS_CONFIG PYTHONPATH GRAPH_ENABLED SEARCH_DISABLED PIPELINE_DISABLED DSH_HOME DOCKER_HOST DOCKER_CONTEXT; for v in $(env | sed -En "s/^((MEMORY_OS|SEARCH|KOS_SEARCH|KOS_GRAPH|DSH)_[A-Z0-9_]*)=.*/\1/p"); do unset "$v"; done && W=<the instance folder> && umask 077 && mkdir -p $W/data $W/blobs $W/logs $W/graph $W/tmp $W/dsh-home && test -f $W/data/models.toml && export PORT=<port> DATA_DIR=$W/data BLOB_DIR=$W/blobs WEB_DIR=<the instance's web build> GRAPH_DATA_DIR=$W/graph TMPDIR=$W/tmp UV_OFFLINE=1 NO_PROXY=127.0.0.1,localhost MEMORY_OS_DSH_PROFILE=owner MEMORY_OS_DSH_PILOT_CAP_USD=2.00 DSH_HOME=$W/dsh-home MEMORY_OS_DOCLING_PYTHON=<the Docling worker's python> MEMORY_OS_DOCLING_TOKENIZER=<the bge-m3 tokenizer.json> MEMORY_OS_LOCAL_DOCUMENT_PANDOC=/opt/homebrew/bin/pandoc && exec node src/main.ts 2> >(tee -a $W/logs/server.log >&2)
   ```
   (In the JSON file the inner quotes and backslashes are escaped as in the local stand.)
   What changes against the current entry:
   - **Code path:** the main copy's server, so the main copy's module.
   - **Profile and ceiling:** `MEMORY_OS_DSH_PROFILE=owner` and `MEMORY_OS_DSH_PILOT_CAP_USD=2.00`,
     or the owner's figure.
   - **`DSH_HOME`:** an empty folder of the instance, so that nothing on the host reads `~/.dsh`.
     The worker sets its own inside the container.
   - **Docling worker:** the same interpreter and tokenizer as the test stand, with the default
     240 s timeout.
   - **Temporary files:** `TMPDIR` inside the instance, mode 700. Docling's and the Harness
     bundle's temporary files then stay inside it.
   - **Docker:** `DOCKER_HOST` and `DOCKER_CONTEXT` are unset, so Docker's current local context
     answers the check of part 4. Every container after the check is pinned to its endpoint `E`.
   - **Clearing:** the variable-clearing loop of the local stand, which also clears `DSH_*`.
   - **Web build:** `WEB_DIR` is the build of step 5.
   - **Unchanged:** the pandoc setting, the ports and the folders.
7. **Start** from the launch entry. The start lines must show:
   - `MODEL_CONFIG_LOADED layer=owner`;
   - the Harness jobs configured;
   - `DOCLING_RUNTIME_CHECKED outcome=available`;
   - `STORE_OPENED schema_version=8`, with its `due` count recorded;
   - search's and the graph's start lines without an error.
8. **Way back**, if AC-80 fails in a way that harms the instance:
   - stop the instance;
   - remove the five invented files of AC-80 from the watched folder, so that the graph copy's
     earlier Enrich does not take them in when it starts;
   - restore `data` and `graph` from the backup;
   - restore the earlier launch entry, whose text is kept in the evidence;
   - start it.

   The earlier models file is inside the backed-up `data`.

#### 9 · Host vocabulary

- Result reasons: none new. The new outcomes are `skipped / model_not_configured`, which the host
  accepts for every kind.
- `harness_reason` values: `pilot_cap_unset` and `sandbox_unverified` (`reason_code` form).
- New block: `HARNESS_SANDBOX_CHECKED` (23 characters, within the relay's `[A-Z_]{1,32}`), with the
  code keys `outcome`, `check` and `layer`. The `check` values are the six codes of part 4 and `-`.
- New fact: `layer` on `HARNESS_HANDOFF_VERIFIED`, a code key.
- Media results: a refusal of `authorize` ends `skipped / speech_text_not_authorized` (part 2), and
  a refusal of `preflight` ends `skipped / model_not_configured`. The host accepts both for media
  (`PipelineResult.ts` line 259).
- `tests/fixtures/host_vocabulary.json`, `PipelineProcess.ts` and the web app do not change.

#### AC-73 · The profile must name the instance's layer, and the customer layer is refused

- **Verified by:** `tests/test_harness_amendment11.py`, offline, with invented models files of each
  layer under `tests/fixtures/harness_a11/` and invented keys.
- **Passes when:**
  - `authorize(roles, "owner", digest)` on an owner file with the Harness jobs and an `all` rule for
    `text` returns keys with `egress == "all"` and `layer == "owner"`. With a `listed` rule it
    admits a listed digest and refuses an unlisted one, `source_refused`.
  - These are refused `profile_refused`, with no job read: `owner` on a synthetic file; `synthetic`
    on an owner file; `customer`, `Owner`, `""` and `other` on either.
  - A customer-layer file with the Harness jobs fails the configuration with `customer_layer_cloud`.
    Under every profile, `authorize` refuses it before any job.
  - On the owner layer, every other refusal of AC-63's table holds: route, model, `uses`, a missing
    job, a missing key.
  - AC-63 and AC-64 pass unchanged under `synthetic`.
- **Trace:** The refusal pairs per case.

#### AC-74 · Nothing is sent without a rule, a ceiling and a verified container

- **Verified by:** The same file. The configuration cases run `config check --json` on invented
  owner-layer files. The describe-time cases drive `_describe_harness` and `describe` under the
  `owner` profile, with a scripted `docker` that records every call and a scripted broker that
  counts requests.
- **Passes when:**
  - **Configuration cases.** An owner file with the two Harness jobs and either no rule naming
    `owner` for `text`, or a rule for `synthetic` only, is refused by `config check --json`. It exits
    2 with `valid: false`, and `errors` holds `job_without_egress` at `jobs.harness_generate.use` and
    at `jobs.harness_review.use`. No `docker` call is made and no request is sent.
  - **Describe-time cases.** Each ends with its part 2 result and `harness_reason`. In each, the
    scripted `docker` sees no `run` and the broker no request. The cases:
    - a `listed` rule without the digest: text `skipped / egress_not_allowed`, `source_refused`;
    - a listed entry with pages: text `skipped / egress_not_allowed`, `source_refused`;
    - media with a `text` rule and no `transcripts` rule: `skipped / speech_text_not_authorized`,
      with `source_refused` in `HARNESS_NOT_PUBLISHED`;
    - media with a missing Harness job, a route that is not the pinned one, and no key: each
      `skipped / speech_text_not_authorized`, with that row's `reason` and `harness_reason` in
      `HARNESS_NOT_PUBLISHED`;
    - the ceiling unset, for a text item and a media item: each `skipped / model_not_configured`,
      `pilot_cap_unset`, with no `docker` call at all;
    - each refusal of the container check, for a text item and a media item: each `skipped /
      model_not_configured`, `sandbox_unverified`.
  - With the profile unset and no `enrich_text`, a text item ends `skipped / model_not_configured`
    and the Harness is not called.
- **Trace:** Per case: the result, `HARNESS_NOT_PUBLISHED`'s facts or the `errors` rows, the `docker`
  call count and the request count.

#### AC-75 · Media on the owner layer goes to the Harness under transcript consent

- **Verified by:** The same file, with an invented whisper base and scripted workers.
- **Passes when:**
  - `describe_routes` answers media `harness` under `owner` on an owner file, and `speech_guide` (or
    `none`) on an owner file under `synthetic`, `""`, `Owner` and with the profile unset. On a
    synthetic file it answers media `harness` under every present profile, `owner` included, as
    SPEC-092's matrix gives. It answers text `harness` in every case where the profile is present.
  - SPEC-092's matrix test (`test_model_config_page.py`) and the `_harness_media` test of amendment
    10 pass unchanged.
  - Under `owner` on a synthetic file, `describe` sends a media item to `_describe_harness`, which
    ends it `skipped / speech_text_not_authorized` with `profile_refused` in the log and no `docker`
    call.
  - Under `owner` on an owner file with a `transcripts` rule, `describe` sends a media item to
    `_describe_harness` with `reader=whisper`. The note leaves out the three speech header keys.
  - Without the rule, the item ends `skipped / speech_text_not_authorized`, with `source_refused` in
    the log.
  - Under `synthetic` on an owner file, media takes the speech guide, as now.
- **Trace:** The route taken, `HARNESS_HANDOFF_VERIFIED`'s `kind`, `reader` and `layer`, the result.

#### AC-76 · The container check and the frozen flags

- **Verified by:** The same file, with a scripted `docker` on `PATH` for each answer, and once with
  the real Docker of the development Mac when the pinned image is present. No model is called.
- **Passes when:**
  - Each of these is refused with its `check`, logs `HARNESS_SANDBOX_CHECKED outcome=refused`, and
    the item ends `skipped / model_not_configured` with `sandbox_unverified`:
    - no `docker` → `docker_missing`;
    - a `tcp://` `DOCKER_HOST`, a context whose endpoint is not `unix://`, or a `unix://`
      `DOCKER_HOST` that differs from the context's host → `context_not_local`;
    - `docker image inspect` exits non-zero with empty standard output, as when the daemon does not
      answer → `docker_unavailable`;
    - an image not found (exit non-zero, standard output `[]`) → `image_missing`;
    - another ID, OS or architecture → `image_mismatch`;
    - a call that passes 4 s → `docker_timeout`.
  - A refusal is not kept: the next item checks again. A success is logged once, and the process
    does not check again. Four threads that reach the first check together cause one check and one
    `HARNESS_SANDBOX_CHECKED outcome=verified`.
  - The scripted `docker` records `DOCKER_HOST` and whether `DOCKER_CONTEXT` is set on every call:
    the check's `docker image inspect`, and every call of `generate` and `review` (setup, broker,
    worker, review, volume and cleanup calls). `DOCKER_HOST` equals the verified endpoint, and
    `DOCKER_CONTEXT` is absent. This also holds after the scripted context is switched to a
    `tcp://` endpoint following the check, and with `DOCKER_CONTEXT` set in the process.
  - With no verified endpoint in the process, `generate` and `review` make no `docker` call and
    raise `harness_runtime_unavailable`.
  - The captured arguments of `generate`'s setup, broker and worker containers, and of `review`'s
    container, equal the verified list of part 4.
  - With the real Docker the check answers `verified`. The evidence records that this case ran.
  - With the shared fixture, every earlier Harness test passes unchanged.
- **Trace:** Per case: `check`, the result, the `docker` calls.

#### AC-77 · The ceiling is required under `owner` and kept per UTC day

- **Verified by:** The same file, with a scripted clock and scripted charges.
- **Passes when:**
  - Under `owner` with the variable unset: `skipped / model_not_configured`, `pilot_cap_unset`, no
    container. Under `synthetic` with it unset: F1's cases of AC-67 pass unchanged.
  - Under `owner` with the variable unset, `_reserve` called directly raises
    `harness_budget_config` (the second check of part 5).
  - Under `owner` at `2.00`:
    - Reservations within one UTC day are refused `harness_budget` once they would pass 2.00.
    - The first reservation after 00:00 UTC is admitted from a zero total.
    - A reservation made before midnight and settled after it changes the new day's total by
      nothing.
  - Under `synthetic` at `0.20`, a scripted midnight does not reset the total.
  - Two threads within one day: the day's total equals the sum of their charges.
- **Trace:** Per case: the totals before and after, and the refusal.

#### AC-78 · The owner layer's log holds counts and codes only

- **Verified by:** The same file. Several invented sources, text and media, are run under `owner`
  through `run` with scripted workers, reviews, refusals, drops and a repair. Each source holds a
  marker string that appears nowhere else.
- **Passes when:**
  - The marker strings, the sources' titles and heading labels, and the invented key occur in no
    captured log line.
  - Every captured line passes the relay's key check, with no `RELAY_DROPPED`.
  - No `diagnostics` folder is created. Each attempt's `HARNESS_DIAGNOSTICS_KEPT` has `files=0`.
  - `HARNESS_HANDOFF_VERIFIED` has `layer=owner`.
- **Trace:** The count of captured lines and of marker hits (0).

#### AC-79 · Nothing else changes

- **Verified by:** The module's test suite and the server's `PipelineVocabulary.test.ts` and
  `PipelineProcess` tests, in the main copy, with SPEC-092's tests among them, and a diff against a
  fixed baseline.
- **The baseline.** The main copy is uncommitted, and another session changes it (SPEC-091 changed
  `model_config.py` during the reading). So, when the build starts, the builder copies these files
  to the task's scratch folder and records their SHA-256 values in the evidence:
  - the four files this build changes: `harness_enrich.py`, `door_steps.py`, `harness_worker.py` and
    `model_config.py`;
  - every file this criterion names as unchanged. For the server and the web app, a sorted list of
    the SHA-256 values of their source files is enough.

  The diff is taken against those copies. A file that also changed outside this build between the
  copy and the check is listed with the other session's change separated, and that change is not
  counted against this amendment.
- **Passes when:**
  - Every test passes, with the shared fixture of part 4.
  - These are unchanged against the baseline, checked by diff:
    - `model_config.py` apart from `harness_media_allowed` (its optional argument and docstring)
      and its call in `describe_routes`;
    - `model_roles.py`, the broker and `harness_validation.py`;
    - the note readers, the converters and `docling_route.py`;
    - the fixture, the server and the web app.
  - `harness_enrich.py`, `door_steps.py`, `harness_worker.py` and `model_config.py` differ from the
    baseline only in the functions the scope of this amendment names.
- **Trace:** Test counts, the baseline's SHA-256 values, and the diff's file list with any change
  by another session shown apart.

#### AC-80 · On the deployed instance, invented files placed in its watched folder end in Harness notes, and nothing else changes

- **Verified by:** One live run on the deployed instance after the switch of part 8. It is run by a Verifier
  that did not build parts 1 to 6, with a model named in the evidence.
  1. Make five invented files of the synthetic layer's persona (Dauren Alzhanov), with no personal
     content and no real address. Check them with the forbidden-strings check (the list kept outside the repository): 0 hits.
     - a Markdown note;
     - a DOCX with a heading and a table;
     - a two-page PDF with one text page and one scanned page;
     - a PNG of a printed page;
     - a WAV of about 30 seconds of synthesized invented speech.

     Each holds a marker string of the form `a11m` and 12 random hex digits, which appears nowhere
     else. The file names are neutral: `a11-check-1.md` to `a11-check-5.wav`.
  2. Place them in the folder the instance watches, in a new subfolder
     `a11-invented-check-2026-12-08` when the watch covers subfolders, otherwise in the folder
     itself. The orchestrator takes that folder's path from the app's folder settings, or asks the
     owner. It does not list the folder's other files.
  3. When each is final, read its note's header over MCP: route, model, `kind`, `eligible_runs`
     present. Read nothing of any other note. Record one screenshot of one invented file's "Note"
     panel in a real browser.
  4. Read the logs (the module's and `$W/logs/server.log`) only this way:
     - the start lines named in part 8 step 7;
     - `HARNESS_SANDBOX_CHECKED`;
     - the lines whose `item_id` or `sha256` belongs to an invented file;
     - for everything else, counts only (`grep -c`): the marker strings, and the describe lines
       (`HARNESS_HANDOFF_VERIFIED`, `DESCRIPTION_*`, `HARNESS_NOT_PUBLISHED`) whose `item_id` is in
       the list recorded at step 1 of part 8.
  5. Repeat step 1 of part 8 for the items that existed before the switch.

  Estimate, recorded before the first paid call beside the task's running total:
  - Harness: USD 0.03 to 0.07 a file;
  - `read_pages`: under USD 0.01 for the picture and the scanned page;
  - search's embeddings: under USD 0.01;
  - about USD 0.15 to 0.40 for the five.

  The graph's "Update graph" is not pressed. A guard over the receipts stops the run at USD 0.75,
  within the owner's USD 3 a task and USD 10 a day.
- **Passes when:**
  - In the process, `HARNESS_SANDBOX_CHECKED outcome=verified layer=owner` comes before the first
    `HARNESS_HANDOFF_VERIFIED`.
  - Each invented file logs `HARNESS_HANDOFF_VERIFIED` with `layer=owner`, `egress=all` and its
    `reader`: `whisper` for the WAV, `text` for the Markdown note, `docling` for the others.
  - Each generation attempt logs `HARNESS_BROKER_READY` and `HARNESS_WORKER_VIEW_VERIFIED`.
  - Each file logs `HARNESS_SOURCE_ACCEPTED` and the note's publication.
  - No invented file logs `DOCLING_FALLBACK` or a `UNIT_FAILED` with a `docling_*` reason.
  - Each MCP note is a Harness note: route `harness`, model `deepseek/deepseek-v4.1-flash`, with
    `eligible_runs`. The WAV's note has no `speech_timeline_version`.
  - The marker strings occur 0 times in either log.
  - No `diagnostics/harness` folder exists in the instance's data folder, checked with `test -d`.
  - The items that existed before the switch are unchanged:
    - the same count;
    - the same SHA-256 of their sorted `(item_id, note_sha256)` pairs;
    - 0 describe lines for their `item_id`s after the switch.

    The exception is items whose unit was waiting at the switch; they are counted from `due`.
  - No file passes the USD 0.20 note cap. The total is under the guard, and listed per file.
  - The launch entry's `MEMORY_OS_DSH_PILOT_CAP_USD` value is recorded.
  - A file that ends otherwise fails this criterion. It is reported with its code, its
    `harness_reason` or `docling_reason`, its time and its spend.
- **Evidence** (counts, codes and the invented files' digests only):
  - per file: the digest, the `reader`, the result, the describe time, the spend and the refused or
    dropped item counts;
  - the start lines' facts;
  - the before and after counts and list digests;
  - the marker count;
  - the screenshot of the invented file.

  No name, path or content of the owner's own files enters it.
- **After the run**, the invented files and their notes are handled as the owner answers
  question 4.

#### Scope of amendment 11

- **Where it is built.** In the code (`apps/mdfy-pipeline/`), after
  SPEC-092's build of `describe_routes` and `harness_media_allowed` is accepted, because the
  instance runs the main copy and SPEC-092 is built there. The other copy has neither function. Copying a whole
  file from the other copy to the main copy would undo SPEC-092's change, so it is not done. The other copy gets these
  functions when the two copies are reconciled, which is a task of its own.
- **Not on SPEC-091.** The build relies on nothing of SPEC-091's build in `model_config.py` and edits
  none of its lines (`ANSWER_JOB` and its branches). If that build is still running, AC-79's
  baseline keeps its changes apart.
- **May change** (paths under `apps/mdfy-pipeline/`):
  - `src/memory_os/harness_enrich.py`: `authorize`'s profile test and `Keys.layer` (part 1); the
    call of the container check and the ceiling test (parts 4 and 5), in a function `preflight`;
    `run`'s `layer` fact; the module's docstring.
  - `src/memory_os/door_steps.py`: only `_describe_harness`'s call of `preflight` after `authorize`
    and before the base is read (parts 4 and 5). `preflight` is called outside the inner `try` that
    maps media refusals (lines 752–759), so its failure reaches the outer handler. `_harness_media`
    is not changed (part 3).
  - `src/memory_os/model_config.py`: only `harness_media_allowed`, which takes the profile as an
    optional argument (part 3), its docstring, and its call in `describe_routes`.
  - `src/memory_os/harness_worker.py`: a new `sandbox_checked` with `SANDBOX_LOCK` and the verified
    endpoint `E` (part 4); the pinned environment for every `docker` child in `_Pipe` and
    `_cleanup`, and the refusal in `generate` and `review` when no endpoint is verified (part 4);
    `_reserve`'s profile, its second check of the ceiling and its day under `owner` (part 5).
  - New `tests/test_harness_amendment11.py`, with fixtures under `tests/fixtures/harness_a11/`,
    invented data only.
  - `tests/conftest.py`, or the existing Harness tests' shared helper: the fixture of part 4 that
    answers the container check `verified` with an invented endpoint.
  - `docs/architecture/MAP.md`: the Harness row. That file holds other sessions' uncommitted
    changes, which are kept.
- **For AC-80** nothing is copied: the build is in the main copy, which the instance runs after the
  switch.
- **The orchestrator's, not the build's** (part 8):
  - the deployed instance's launch entry in the launch configuration;
  - the instance's models file;
  - the web build in a folder outside the repository;
  - the backup.
- **Must not change:**
  - `model_config.py` beyond the function above; `model_roles.py`, the broker and
    `harness_validation.py`;
  - `door_steps._harness_media`, and every existing test, SPEC-092's route matrix included;
  - both note readers, the converters, `docling_route.py` and `speech/`;
  - `Diagnostics`;
  - `IMAGE` and every container flag;
  - the budgets per attempt and per note, the prompts, the pinned route and every refusal code;
  - amendment 10's conversion rules;
  - the fixture, the server, the web app, search and the graph;
  - the local stand and its models file;
  - notes already published.
- **Order.** Built on amendment 10 as built and corrected, and on SPEC-092's accepted build. Parts
  1 to 6 are built and accepted offline first (AC-73 to AC-79). Then come the owner's answers to
  questions 1 and 2, the switch, and AC-80.
- **Size:**
  - about 105 to 150 source lines: `authorize` and `Keys` about 10; `preflight` about 20;
    `sandbox_checked` with its lock about 50; the pinned environment about 6; `_reserve`'s profile,
    second check and day about 22; `door_steps` about 4; `harness_media_allowed` and its call about
    3; the log fact 1;
  - about 400 to 500 test lines with fixtures, and the shared fixture about 15;
  - the switch: about 15 lines of the models file, one launch entry, one web build, one backup;
  - AC-80: about one hour with the switch, about USD 0.15 to 0.40.

#### Open questions of amendment 11

1. 2026-12-08 · [owner, blocks the switch, not the build] **The daily figure for Harness Enrich in
   the deployed instance.** Proposed: USD 2.00 a day (`MEMORY_OS_DSH_PILOT_CAP_USD=2.00`, kept per UTC day,
   part 5). That is about 150 short or 30 long notes, and at least 10 at the note cap. Pictures,
   search and the graph are not counted in it. Accept 2.00, or name a figure.
2. 2026-12-08 · [owner, blocks the switch, not the build] **What the deployed instance loses until the later
   slices.**
   - A file whose Markdown passes 64 KiB gets no Harness description and keeps its converted note,
     with `section_map_limit`. By a rough estimate, not measured, that is about 20 to 30 pages of
     dense text or a recording of roughly 20 to 30 minutes.
   - A recording's note has no clickable time links.
   - A file Docling refuses has no note, with its reason.

   The earlier Enrich gave all three. Switch now, as product decision 368 says, or wait for slice 3 (sources over
   64 KiB) of amendment 10's next slices? Recommended: switch now. Notes made before the switch keep
   theirs.
3. 2026-12-08 · [non-blocking, reading of product decision 368] **"Only Docling" on the deployed instance.** Product decision 368's
   "the same path as his test stand" is read as including amendment 10 part 7: no earlier reader as
   Docling's fallback. If he wants the earlier readers kept there, part 7's gate would exclude
   `owner`. The file would then get a note without a description (`earlier_base`). That is a few
   lines and his word.
4. 2026-12-08 · [owner, non-blocking] **The five invented files of AC-80.** After the evidence is
   recorded, they are removed from his watched folder, and the app removes their notes as for any
   deleted file. Or they stay in his Lake and search. Default: removed.
5. 2026-12-08 · [non-blocking] **A restart refills the day's room**, because the total lives in the
   process. A day total kept in the module's store is a later change.
6. 2026-12-08 · [non-blocking] **The Docling interpreter is in a temporary folder.** It is the test stand's `t325-worker` venv, which a restart of the Mac may remove. Every switched kind would
   then end `failed / docling_unavailable`. Moving it to a lasting path is the orchestrator's task,
   for both entries.
7. 2026-12-08 · [non-blocking] **The instance follows the code.** Whatever a later session
   copies into the main copy reaches the deployed instance at its next restart. The orchestrator restarts it
   only after a chain change is accepted.
8. 2026-12-08 · [non-blocking] **Spend outside the ceiling.** `read_pages` (pictures and scanned
   pages), search's embeddings and the graph have no ceiling in this instance. A ceiling for them
   is a change of their own modules.

### Verifier reading of amendment 11 2026-12-08

Read: amendment 11 above, against the code (`apps/mdfy-pipeline/`), not the other copy's.
The code read was `harness_enrich.authorize`, `Keys`, `run` and `Keeper`; `door_steps.describe`,
`_harness_media`, `_describe_harness`, `_compare_docling` and the default Docling dispatch;
`model_config.harness_media_allowed`, `describe_routes` and `_job_egress_errors`; `harness_worker._reserve`,
`_docker`, `_Pipe`, `_cleanup`, `_container`, `_trusted`, `generate` and `review`; the broker's provider table;
`door.start`, `door_store` (schema, `_migrate_to_8`, `receive`); `docling_route.decide`; the fixture's keys;
the two launch entries, by their structure only; and the test stand's Harness job tables, without key
lines. `docker image inspect` of the pinned ID and `docker context inspect` were run. No model or server
was run. The instance's models file was not read.

**The main copy is moving under this reading.** The main copy's `model_config.py` changed at 16:15 today, during
this reading. It now has `ANSWER_JOB` (line 35), from SPEC-091's build by another session. The functions
this amendment names read the same as before, but `harness_media_allowed` and `describe_routes` are now
at lines 1673 and 1679, not 1628 and 1634.

**Confirmed.**

- **The profile and layer rule.** `authorize` (lines 260–294) refuses at line 266, before any job is
  read, and `_describe_harness` calls it first (line 753), before the base is read or any container
  starts. Part 1's rule turns the literal `synthetic` into "the profile is `synthetic` or `owner` and
  equals `eff.layer`". That refuses `customer`, `""`, `Owner`, unknown values and every mismatch. A
  customer-layer file with a cloud provider is invalid (`customer_layer_cloud`). An empty profile
  makes `describe_routes` answer text `harness`, and then `authorize` refuses it. Media falls to the
  speech guide through `harness_media_allowed(eff, "")`.
- **Egress on the owner layer.** `Policy.decide` and `_transcript_egress` match by `eff.layer`. A Harness
  job with no owner rule makes the file invalid (`job_without_egress`, line 1072). So only the file's
  own `owner` rules, which carry `models` and `recorded`, can admit an item. The broker's own provider
  table has `only: ["wafer", "deepinfra"]` (lines 18–20), so the job's `allow_fallbacks = true` cannot
  reach a provider outside product decision 352's allowlist.
- **The container facts.**
  - `IMAGE` is at line 23. `_container` (line 998) and `_trusted` (line 1004) hold the flags part 4
    lists.
  - The setup container runs `--network none`. The worker (lines 1072–1080) has the two tmpfs mounts
    and read-only socket and input mounts.
  - On a Mac with Docker Desktop the pinned ID inspects as `linux arm64`. The current context is `desktop-linux`, with
    a `unix://` endpoint.
  - The only caller of `generate` and `review` is `harness_enrich.run`, through `_describe_harness`.
    So a check called from `preflight` there guards every Harness request.
- **Diagnostics are off.** `Keeper` writes only on `synthetic`. On any other layer it sets `reason =
  "layer"`, and `close` logs `HARNESS_DIAGNOSTICS_KEPT files=0 bytes=0 reason=layer`, so AC-78 holds as
  written.
- **No new key can carry text.** In the fixture, `outcome`, `check` and `layer` are `code`,
  `harness_reason` is `reason_code`, and `HARNESS_SANDBOX_CHECKED` matches the relay's `[A-Z_]{1,32}`.
  Every new value is a fixed enumeration.
- **Not re-run before the switch.**
  - `door.start` opens the store, logs `STORE_OPENED due=` and starts the worker, and it queues nothing.
  - `_migrate_to_8` adds `publication_seq`, `publication_stream` and `fragment_metadata`, and it
    touches no unit state or `note_sha256`.
  - `receive` of a known digest answers `seen_again`. It restarts only an `unknown` item of a
    promotable kind, and `routes.py` is identical in the graph and main copies.
- **The way back.**
  - The graph copy is schema 7, and both copies refuse a newer store (`version > SCHEMA_VERSION`). So
    the backup of step 3 is the only way back, as the amendment says.
  - Nothing in the migration touches `blobs`.
- **The switch's models file.** The two job tables are byte-for-byte the test stand's, without key
  lines.
- **The launch line.** It matches the local stand's structure: the clearing loop, `DSH_*` cleared
  before `DSH_HOME` is set, and `UV_OFFLINE`.
- **SPEC-093 part 7.** Amendment 11 has no part on the bare evidence pair `[a, b]`. Nothing duplicates
  SPEC-093 part 7.
- **Checkability.** AC-73, AC-75, AC-76, AC-77, AC-78 and AC-80 can be checked as written, given fix 2's
  case. AC-74 and AC-79 need fixes 3 and 4.

**Blocking.**

1. **Part 2's table gives the wrong result for media.**
   - The cause: `_describe_harness` (lines 751–759) turns every `authorize` refusal of a media item
     into `skipped / speech_text_not_authorized`, keeping the exact reason only in the log line. So a
     missing job, a wrong route, a profile mismatch or no key ends a media item
     `speech_text_not_authorized`, not `model_not_configured` or `egress_not_allowed`.
   - The fix: add under the table, "For a media item every refusal of `authorize` ends `skipped /
     speech_text_not_authorized`. Its `reason` and `harness_reason` are kept in `HARNESS_NOT_PUBLISHED`
     (lines 751–759, unchanged). The rows `pilot_cap_unset` and `sandbox_unverified` hold for media as
     for text, because `preflight` runs after that inner `try`, and its `HarnessFailure` reaches the
     outer handler (line 821)."
   - Say the same in part 4's sentence on the refusal. In the scope's `door_steps.py` entry, add
     "`preflight` is called outside the inner `try` that maps media refusals".
2. **The verified endpoint is not the one every later run uses.**
   - The cause: the check is kept for the process. But every `docker` child (`_Pipe` at line 819,
     `_cleanup` at line 897) inherits the environment and Docker's current context, which is
     global state in `~/.docker/config.json`. A `docker context use` in any shell after the check
     sends the next container to another endpoint, and no check runs again.
   - The fix, in part 4:
     - "`sandbox_checked` keeps the verified endpoint `E` (the `unix://` host it read). Every `docker`
       child of `harness_worker` runs with an environment that is `os.environ` without
       `DOCKER_CONTEXT`, plus `DOCKER_HOST=E`. That covers `_Pipe`, `_cleanup` and so `_run`.
       `DOCKER_HOST` takes precedence over the configured context, so a later context switch cannot
       move a run. The container flags do not change."
   - Add to AC-76: "the scripted `docker` records `DOCKER_HOST` on every call of `generate` and
     `review`. It equals the verified endpoint, and `DOCKER_CONTEXT` is absent, also after the
     scripted context is switched following the check."
   - Add the env pinning to the scope's `harness_worker.py` entry (about 6 lines).
3. **Two of AC-74's cases cannot reach `_describe_harness`.**
   - The cause: "no rule naming `owner` for `text`" and "a rule for `synthetic` only" in an owner file
     leave the Harness jobs with no matching rule. The file is then invalid (`job_without_egress`,
     `_job_egress_errors`, line 1072), and no describe runs. Part 2's paragraph under the table says
     so.
   - The fix: in AC-74, move these two cases to a first bullet: "refused by `config check --json` with
     `job_without_egress` for `harness_generate` and `harness_review`; no `docker` call and no
     request." Keep the other cases (a `listed` rule without the digest; a listed entry with pages;
     media without a `transcripts` rule; the ceiling unset; each container refusal) as describe-time
     cases with their part 2 results, applying fix 1 for media.
4. **AC-79 has no fixed baseline.**
   - The cause: the main copy is uncommitted, and another session changed its `model_config.py` during this
     reading (SPEC-091). So "differ from SPEC-092's accepted build only in the functions named" cannot
     be checked.
   - The fix: "When the build starts, the builder copies the four files `harness_enrich.py`,
     `door_steps.py`, `harness_worker.py` and `model_config.py`, and every file AC-79 names as
     unchanged, to the task's scratch folder. Their SHA-256 values are recorded in the evidence. The
     diff is taken against those copies. A file that also changed outside this build between the copy
     and the check is listed with the other session's change separated, and is not counted against
     this amendment."

**Non-blocking.**

5. Part 5 does not say how `_reserve` learns the profile. Say "`_reserve` reads
   `MEMORY_OS_DSH_PROFILE` from the environment, as it reads the ceiling". Say also that under `owner`,
   `_reserve` itself refuses an unset ceiling (`harness_budget_config`), as a second check behind
   `preflight`.
6. Several describe threads can reach the first check at once. Hold a lock across `sandbox_checked`, so
   that AC-76's "a success is logged once" holds under concurrency.
7. A Docker daemon that does not answer makes `docker image inspect` exit non-zero with empty stdout. A
   missing image prints `[]`. Map the first case to `docker_missing` or a new `docker_unavailable` code
   (code form), not to `image_missing`.
8. Step 4 of part 8: if `config check` does not exit 0 (for example, a job that is `same_as =
   "enrich_text"`), stop and put the earlier file back from the backup before any start. Also expect the
   `openrouter` provider to be the cloud endpoint `https://openrouter.ai/api/v1` with no `forwards_to`,
   since `authorize` refuses any other (`route_refused`).
9. Part 8's way back: remove the five invented files from the watched folder before starting the graph
   copy again, so that its earlier Enrich does not take them in.
10. Cite the main copy's lines by function name, or update them: `harness_media_allowed` is now at line 1673
    and `describe_routes` at 1679.

The section stays `draft` until fixes 1 to 4 are in. Building it still needs the owner's word.

### Verifier closing check of amendment 11 2026-12-08

The fixes were checked against the code, and the diff against the copy from before the edit
was read.

- **Fixes 1 to 4 are applied as given.**
  1. Media refusals end `skipped / speech_text_not_authorized` (lines 752–759). `preflight` sits outside
     that inner `try`, so its refusals reach the outer handler (lines 819–822). `PipelineResult.ts` line
     259 accepts both `model_not_configured` and `speech_text_not_authorized` for media.
  2. The endpoint is pinned: `E`, `DOCKER_HOST=E` and no `DOCKER_CONTEXT` for `_Pipe` and `_cleanup`.
     Without `E`, `generate` and `review` refuse, and the shared fixture supplies an invented `E`.
  3. AC-74's two no-rule cases go through `config check --json`. `job_without_egress` is at line 1072,
     and `invalid_model_config` refuses the start (`cli.py` line 78).
  4. AC-79 has a baseline of copies and SHA-256 values, with any change by another session shown apart.
- **Points 5 to 10 are applied.** The facts they cite hold:
  - `harness_budget_config` is a stop that ends `model_budget`;
  - a `recorded` value over 200 characters is refused `egress_rule_invalid` (line 731);
  - `same_as_invalid` exists;
  - `docker image inspect` of a missing ID prints `[]` and exits 1 under Docker Desktop.
- **The extra fix is right.** `harness_media_allowed(eff, profile=None)` keeps "synthetic: yes" and adds
  "owner: only under `owner`". SPEC-092's `matrix()` (profiles `None`, `synthetic` and `""`, layers
  `synthetic` and `owner`) expects media `harness` exactly for a present profile on a synthetic file,
  so it passes unchanged. "Layer equals profile" would have broken its `""` case. `_harness_media` has
  no caller in `src/`, only its two tests (`test_harness_amendment10.py` line 219,
  `test_model_config_page.py` line 121), and stays unchanged. On a synthetic file under `owner`,
  `authorize` refuses, and nothing is sent.
- **No conflict with SPEC-092 or SPEC-091.**
  - `describe` still takes its route only from `describe_routes`.
  - SPEC-091's `ANSWER_JOB` branches (lines 35–44, 588–596, 659, 981–984) touch neither
    `harness_media_allowed` nor `describe_routes`, and this build edits none of them.

Status `ready`. Building it still needs the owner's word.

### Amendment 12, the Harness diagnostics kept in the deployed instance for 7 days 2026-12-08

**Status of this section: `ready`** (Verifier reading 2 of 2026-12-08, below; its non-blocking findings
are for the build to take). The front matter stays `ready`, because the builds of amendments 10 and 11
rely on it.

The owner's decisions it carries out (product records, `docs/decisions/`):
- **Product decision 368** (2026-12-08), its section "Harness diagnostics kept in the deployed instance for 7
  days". The first long file in the deployed instance got no description: all three Harness attempts were
  refused, and the log held only steps, counts and codes, because part 6 of amendment 4 keeps the
  restricted diagnostics on the synthetic layer only. He asked (translated): "the logs, the traces of
  the Harness itself should show what the model did". Asked as a structured question, he chose "Да,
  7 дней" (translated: "Yes, 7 days"):
  - for every Enrich run in the deployed instance, the full Harness transcript and the refused proposal are
    kept inside the instance folder only, mode 600, and deleted after 7 days;
  - an agent reads them only on his word for a named file; repositories and records get counts and
    codes only;
  - scope: the deployed instance (layer `owner`) only. Other instances of a non-synthetic layer keep the
    synthetic-only rule.
- **Product decision 370** (2026-12-08). Harness Enrich becomes a free draft pass, then two or three
  review passes, in its own specification, which is being written (here "the passes' specification"). It says that this amendment still applies: every
  pass's transcript is kept. So this amendment ties the transcript to the **Harness call** itself,
  not to today's attempt loop.

The project's data rules (`AGENTS.md`, "Data") hold throughout. The diagnostics of the deployed instance hold
his natural-layer text. They stay in the deployed instance's data folder, and nothing copies them out.

**What this amendment does.**
- An instance opts in explicitly with one launch variable, `MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS`,
  valid only under the profile `owner` on a models file of layer `owner`. No instance gets it by
  default.
- Under the opt-in, the writer of amendment 4 part 6 writes the same files it writes on the synthetic
  layer. It adds one transcript file per Harness call, written on the host from the rows the call
  already streams to the host. Today the host reads those rows and keeps none of them.
- The kept files are deleted after the opted-in number of days (at most 7), within a size cap. A sweep
  does this whether or not a describe runs, while the service runs.
- The log gains counts and codes only. No route, tool, log line or record reads the kept files.

Nothing else of the Harness changes: no container flag or mount, the image, the worker script, the
broker, the checks, the budgets, the prompts, the note format or the conversion rules. A transcript
never changes a describe result: nothing is added to the call's time, and every write failure is
swallowed.

#### What was checked in the code

Read in the main copy (`apps/mdfy-pipeline/`) on 2026-12-08. **Line numbers are the
main copy's**, each with its function's name. The Harness's local source checkout was read for the shape
of its output. No model, server, stand or container was run.

**Today's diagnostics do not hold the Harness transcript.**
- `harness_enrich.Keeper` (lines 923–992) writes, per attempt folder `a<N>`:
  - `attempt.json`, `prompt.txt`, `BOUNDARIES.json`, `PREVIOUS.json` (a repair);
  - `proposal.json`, `candidate.md`, `claims.json`, `candidate.relabeled.md`,
    `candidate.published.md`;
  - each review call's prompt and reply (`review-<call>.prompt*.txt`, `review-<call>.reply*.txt`);
  - `window-<n>.results.json`, `drops.json` and `findings.json`.

  These are the `keeper.put` calls at lines 1170–1798. SPEC-093's build adds an epoch-level
  `structure/` folder through `Keeper.epoch_put`, also only while the writer writes.
- So the refused proposal (`proposal.json`) and its findings (`findings.json`) are kept on the
  synthetic layer. The lead agent's own work is not: its answers, its reasoning, and its tool calls
  and results are in none of these files.
- The worker runs `dsh --profile headless ... --json` (`harness_worker.WORKER`, lines 370–384) in a
  container started with `--rm` (`_container`, line 1094), with `DSH_HOME=/work/dsh` on the 64 MB
  `/work` tmpfs (`generate`, lines 1167–1171). The session files live there and are destroyed with
  the container. The host's own `DSH_HOME` (`$W/dsh-home`, `$S/dsh-home`) is only set so that nothing
  on the host reads `~/.dsh`. Nothing writes there.

**But the lead's turns already reach the host.** `dsh --json` writes one JSON line per event of the
lead's session (`packages/bundle/headless/src/json-stream.ts`, `projectJsonRun`, lines 258–312):
- `text` and `thinking`, with the committed answer and reasoning of each step;
- `tool_call`, with the call's parsed `input`;
- `tool_result`, with the `result` text;
- `status` (turn and step starts and ends, with usage), `session` and `final`.

Every string is cut at 8 KiB (`MAX_STRING_BYTES`, line 16), and every line at 32 KiB
(`MAX_EVENT_BYTES`, line 19), with `truncated: true` when cut. `final` is not cut. Only the lead's
session is projected (line 258): a child agent's turns are not.

The host reads these lines in `generate`'s loop (`_Pipe.rows`, lines 858–894, then
`_Progress.receive`, lines 730–781), and it keeps and logs none of their text. The observer plugin
(`OBSERVER`, lines 129–226) sees every session's events, the children's included. Today it prints them
shaped to identifiers, counts and fixed codes (`carrier_observe`). The broker's rows (requests,
outcomes, tokens, refusals; counts and codes) reach the host through `receive_broker` in `generate`.

**The writer and its retention.**
- `Diagnostics(folder, layer, label)` (lines 873–880) is built in `door_steps._describe_harness`
  (lines 815–816) with the service's instance folder (`$DATA_DIR/mdfy-pipeline`) and the models
  file's resolved layer. `Keeper.__init__` (lines 927–950) sets `reason = "layer"` on any layer but
  `synthetic`. Otherwise it prunes and writes under `<instance>/diagnostics/harness/`.
- `prune(root, now, max_age, cap)` (lines 895–912) works as follows:
  - it deletes epoch folders older than `max_age` (default `RETENTION_SECONDS`, 14 days), then the
    oldest until the total is at most `cap` (default `RETENTION_BYTES`, 256 MiB);
  - it runs only at the start of a Harness describe, so an instance that stops describing keeps its
    folders indefinitely.
- `Keeper.close` (lines 984–992) logs one `HARNESS_DIAGNOSTICS_KEPT` per attempt: `files` and `bytes`,
  or `files=0 bytes=0 reason=<layer|write_failed>`.
- Harness calls in `harness_enrich`:
  - the attempt's `generate` call in `run` (lines 1589–1592);
  - the structured route's window segmenter, which receives `generate` as an argument
    (`harness_structured.segment_protected_windows`, called at line 1576). Its `generate` calls are
    real Harness sessions.
  - `review` and SPEC-093's `structure` are single trusted calls, not Harness sessions. Their prompts
    and replies are kept by `Keeper.put` and `epoch_put`.
- `door.start` (line 176) runs once per service start. The door has a `stopping` event (line 151).
  `_trace` writes `operation=<id>` on every line (lines 118–122), and the relay drops a line without
  it (`PipelineProcess.ts` line 280).
- The server passes every `MEMORY_OS_*` variable of its own environment to the service
  (`apps/server/src/PipelineEnvironment.ts` line 27). A new variable needs no server change.
- The relay's key forms (`tests/fixtures/host_vocabulary.json`) cover every key this amendment logs,
  so the fixture and the server do not change:
  - `mode`, `reason`, `layer`, `role`, `outcome` and `check` are `code`;
  - `bytes`, `kept`, `prunes`, `rows`, `call` and `harness_attempt` are `counter`;
  - `files` is `tally_or_count`.

#### 1 · The opt-in

One variable of the service's environment, set in the launch entry:
`MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS`.

A new function `harness_enrich.diagnostics_mode(layer, environ)` answers, in this order:

| Case | Mode | `reason` |
|---|---|---|
| Variable absent, layer `synthetic` | `synthetic_14d`: today's writer, 14 days, 256 MiB | `-` |
| Variable absent, any other layer, missing or unknown | `off` | `layer` |
| Variable present, `MEMORY_OS_DSH_PROFILE` not exactly `owner` | `off` | `owner_days_profile` |
| Variable present, profile `owner`, layer not exactly `owner` | `off` | `layer` |
| Variable present, profile `owner`, layer `owner`, value not exactly one digit `1` to `7` | `off` | `owner_days_invalid` |
| Variable present, profile `owner`, layer `owner`, value `N` in `1`…`7` | `owner_<N>d`: N days, 1 GiB | `-` |

- "Present" includes an empty value. `""`, `0`, `8`, `07`, `7.0`, ` 7`, `7 `, `+7`, `-1` and `seven`
  are refused `owner_days_invalid`.
- A present variable under the profile `synthetic` turns the synthetic stand's writer **off**
  (`owner_days_profile`). The variable belongs to one launch entry. A stand that carries it by mistake
  says so in its start line, and nothing is written under a rule nobody chose. Its existing folders
  are still pruned at 14 days by the sweep (part 4).
- A refusal never stops the service and never changes a describe result. Enrich runs as without the
  variable. Only the writer is off, and the start line and every attempt say why.
- The layer `customer` is never opted in. Under the profile `owner` with a customer file, `authorize`
  refuses before any run (amendment 11, part 1), and the mode answers `off` / `layer`.

`Keeper.__init__` takes its mode from `diagnostics_mode(target.layer, os.environ)`, as `_reserve` reads
the profile and the ceiling from the environment (amendment 11, part 5). `Diagnostics` and
`door_steps` do not change. With the variable absent, every answer is today's.

#### 2 · What is kept, and where

**Where.** As amendment 4 part 6 gives: `<instance>/diagnostics/harness/<item>-<epoch>/`, where
`<instance>` is the service's instance folder inside the instance's data folder
(`$DATA_DIR/mdfy-pipeline`).
- Folders are made with mode 0700 and files with 0600, whatever the umask: by the existing
  `_private_dir`, and by `os.open(..., 0o600)` with `O_NOFOLLOW` and an explicit `chmod`, as
  `Keeper.put` does.
- The launch entry also runs under `umask 077`.
- Nothing is written outside that folder: not to the host's `DSH_HOME`, `TMPDIR` or the log folder.

**What.** In the modes `synthetic_14d` and `owner_<N>d` the writer keeps:
- every file listed under "Today's diagnostics" above, the refused proposal (`proposal.json`) and its
  findings (`findings.json`) included, and SPEC-093's `structure/` files once that is built;
- **one transcript file per Harness call**, `harness-call-<K>.jsonl`, where `K` counts the epoch's
  Harness calls from 1. It goes in the attempt folder open at the call (`a<N>/`). When no attempt is
  open, for example a pass of the passes' specification that does not open one, it goes in `<epoch>/calls/`.

**What a transcript file holds**, one JSON object a line, in the order the host received them:
1. `{"mdfy_call": K, "role": "<generation|segment>", "attempt": N or null}`.
2. Every row the worker's standard output gave the host, as `{"worker": <row>}`:
   - the lead's `session`, `status`, `text`, `thinking`, `tool_call`, `tool_result` and `final`
     rows as `dsh --json` wrote them (each string at most 8 KiB, flagged `truncated`);
   - the observer's `carrier_observe` rows;
   - while the writer writes, the observer's `carrier_transcript` rows of part 3: every session's events,
     the children's included, with strings up to 64 KiB;
   - the export's row. A `carrier_proposal` keeps only its byte count, since the proposal is
     `proposal.json`.
3. Every row of the call's broker, as `{"broker": <row>}`: request numbers, upper charges, outcomes,
   providers, token counts and refusal codes. The broker's control line, with the key, is input to the
   broker and never a row.
4. `{"mdfy_end": "<outcome>", "rows": R, "bytes": B, "capped": true|false}`.

**What such a transcript lacks, compared with the session files inside the container:**
- **Spill files.** A tool result over the spill limit streams as its shortened text with the
  runtime's footer. The full text is in `/work/dsh-spill-*`, which is not kept. What the model then
  read of a spill file streams as that read's result, so what the model saw is kept; what it never
  read is not.
- **Strings over 64 KiB and observer lines over 512 KiB** are cut and flagged (part 3). The lead's
  rows from `dsh --json` are cut at 8 KiB. That covers every read result under the overlay's
  `readMaxBytes` of 12 KiB and most reasoning blocks, through the observer's rows.
- **Event types outside part 3's list**, for example the streaming deltas of `assistant/attempt`. The
  committed `assistant/message` holds the same content.
- **What happened after the last row the host read** when a deadline or a cancellation removed the
  container. Everything streamed before is kept.
- **The raw bytes of each upstream request** as the broker sent them. Each is the session's history
  up to that turn plus the task (`prompt.txt`) and the overlay (`HARNESS_LEAD_INPUT overlay_sha256`),
  so keeping them would repeat the transcript once per turn (question 2).
- **The session's own persisted format**, compaction's rewritten history included. The stream shows
  the compaction events and their summaries instead.

None of these is needed to see what the model did, and none needs a step inside the container after
the agent ends. So **the earlier design's export of the session files is dropped**: no
`session.py`, no change to `WORKER`, no step that can meet the deadline (the reading's findings 1 and
3).

**The transcript is not attested.** Its rows come from processes inside the sandbox. The agent runs
with `workspace-write`, as the same user as `dsh`, and its tools could write lines into `dsh`'s
output. It is kept as diagnostics and never trusted: the host never acts on a transcript row beyond
what `_Progress.receive` does today. The broker's rows come from the trusted container. AC-87
compares the transcript's counts with them.

The transcript never holds a key. The worker has only the placeholder
`DEEPSEEK_API_KEY=local-transport-only`, and the real key stays in the broker's control line.

**The transcript is kept wherever the writer writes**, on the synthetic layer too (question 1). It is
one rule and the same code. The synthetic stands are where a defect of the deployed instance is reproduced on
invented data.

#### 3 · Every session's events, through the observer

The lead's `dsh --json` rows hold no child's turns and cut strings at 8 KiB. Under product decision
370 the Harness reads a whole long file "as it sees fit", which is where children (subagents) work,
and his failing files are long. So the observer adds full rows, only when armed:
- **Arming.** `_archive` gains `transcript=False`. When true, it adds an empty file
  `/work/inputs/transcript.on` to the bundle, after the archive's size check, so it never makes an
  input refused. `generate` arms it exactly when it is given a sink (part 4). `/work/inputs` is
  read-only to the agent.
- **The observer** (`OBSERVER`) checks `existsSync("/work/inputs/transcript.on")` once, when it is
  applied. When armed, for each session event whose session (and parent, if any) passes today's
  identity test and whose type is one of `turn/start`, `turn/end`, `step/start`, `step/end`,
  `assistant/message`, `tool/call`, `tool/result`, `subagent/catalog`, `subagent/descriptor`, the four
  `tool-workflow/*` types, the four `compaction/*` types and `llm/retry`, it prints
  `{"carrier_transcript": {"session": id, "parent": parent, "event": type, "data": <bounded data>}}`.
  This is in addition to today's `carrier_observe` row, which does not change.
- **The bound.**
  - Every string and key is cut at 64 KiB of UTF-8, at a whole character, and the row gets
    `"truncated": true`. Nesting past depth 32 becomes `"[truncated: depth]"`.
  - If the line is still over 512 KiB, `data` is replaced by `{}` with `"truncated": true`.
  - So no line reaches `MAX_LINE` (768 KiB), and `harness_output_limit` cannot be caused by it.
  - Serialization errors are caught, and the event is skipped.
- **Unarmed,** the observer prints exactly today's rows.
- `_Progress.receive` ignores `carrier_transcript` rows. They change no count, measure or check.

The container flags, the mounts, `WORKER`, `EXPORT`, `BRIDGE` and the overlays do not change. The
worker's standard output grows by the armed rows, which the host already reads continuously.

#### 4 · The writer, tied to the Harness call

- **One door for every Harness call.** A new `Keeper.harness_call(role)` is a context manager that
  yields a sink, or `None` when the writer does not write.
  - **On entry,** it takes the next `K`, creates `harness-call-<K>.jsonl` (part 2's place, 0600,
    `O_NOFOLLOW`), and writes the first row.
  - **The sink.** A callable `sink(source, row)`. It appends one line per row and never raises.
  - **The cap.** At 32 MiB the file stops growing and `capped` becomes true.
  - **On exit,** whether the call returned or raised, it writes the end row, with the outcome `ok`,
    or the call's `RuntimeError` code when it fits the code form, or `failed`. It closes the file and
    logs `HARNESS_TRANSCRIPT_KEPT` (part 6).
  - **A write failure** stops that file, logs `check=write_failed`, and never reaches the describe
    result.
- **Every Harness call goes through it.** In `harness_enrich`, every call of `harness_worker.generate`
  passes `transcript=<sink>` from `keeper.harness_call(...)`:
  - the attempt's call in `run` (role `generation`);
  - the window segmenter's calls (role `segment`), through a wrapper that `run` passes to
    `segment_protected_windows` in place of `generate`. The wrapper opens a new
    `keeper.harness_call("segment")` per call. `harness_structured.py` does not change.

  **The passes of product decision 370 are Harness calls.** Each pass (the draft and every review pass) calls
  `generate` through `keeper.harness_call`, with its own role name. If the passes' specification runs the Harness
  through another worker function, that function takes the same `transcript` sink. This is a
  requirement on the passes' specification, and AC-82's check that every call got a sink applies to it.
- **`generate(..., transcript=None)`.** When a sink is given:
  - `_archive` is called with `transcript=True`;
  - every row the worker loop reads is passed to `sink("worker", row)` just before
    `state.receive(row)`, a `carrier_proposal` reduced to its byte count;
  - every broker row is passed to `sink("broker", row)` at the top of `receive_broker`, so the rows
    read by `_wait_broker` and `_drain_broker` are included.

  Nothing else in `generate` changes: not its loop, its guards, its deadline or its result. Without a
  sink, `generate` is today's.
- **`review` and SPEC-093's `structure`** get no sink. They are not Harness sessions, and their
  prompts and replies are already kept.
- **Retention by mode** (the writer's prune at each describe, as today):
  - `synthetic_14d`: `prune(root)`, unchanged;
  - `owner_<N>d`: `prune(root, max_age=N * 86400, cap=OWNER_RETENTION_BYTES)`, where
    `OWNER_RETENTION_BYTES` is 1 GiB.

  The age of an epoch folder is the newest modification time in it (`_tree_mtime`), as today.
- **The sweep.** A new `harness_enrich.sweep(instance, layer, environ, stopping, trace)` is called
  once in `door.start`, on every instance, with or without a models file (the layer is then `None`).
  It starts one daemon thread named `diagnostics-sweep`.
  - **When.** It prunes `<instance>/diagnostics/harness/` at once, then each time
    `stopping.wait(SWEEP_SECONDS)` (3,600) returns false. It ends when the door's `stopping` event is
    set.
  - **How long things are kept:**
    - under `owner_<N>d`: N days, 1 GiB;
    - on the synthetic layer: 14 days, 256 MiB;
    - on any other instance: 7 days, 1 GiB.

    This deletes what an earlier opt-in left after the variable is removed or turned invalid, and
    what a synthetic stand left while it carried the variable.
  - **Only when the folder exists.** It never creates the folder, and it logs nothing when there is
    none.
  - It catches every exception of a round, logs nothing of it but the counts it has, and goes on to
    the next round.
  - The sweep and the writer's prune hold one lock (`DIAGNOSTICS_LOCK`). An epoch being written has a
    recent modification time and is never old enough to delete.
- **Deletion holds while the service runs.** A stopped service deletes nothing. Its files older than
  the limit are deleted at its next start, by the sweep's first round.
- `Keeper.open` resets nothing of the transcript: `K` counts per epoch, and each call's file is
  closed on exit. An attempt in which no Harness call was made has no transcript file. Its
  `HARNESS_DIAGNOSTICS_KEPT` says so through the absence of `HARNESS_TRANSCRIPT_KEPT` for that
  attempt.

#### 5 · Who reads the kept files

- No HTTP route, MCP tool, log line, relay, publication feed, scenario driver or search or graph
  module reads, lists or copies them. This is today's rule of amendment 4 part 6, now also on the
  owner layer.
- **On the deployed instance an agent opens a kept file only on the owner's word for that named file**, given
  in the conversation and recorded in the task (date, file, purpose) before the file is read.
  - What is read is not copied into any record, repository or evidence.
  - A file name is not content, but it holds an item identifier. So records give only counts, sizes
    and modes: `find … -type f | wc -l`, `du -sk`, and the counts of folders not 0700 and of files
    not 0600.
- A copy of the instance's data folder (a backup) carries the diagnostics past their 7 days. The
  backup of amendment 11 part 8 was made before any diagnostics existed. A later copy leaves out
  `mdfy-pipeline/diagnostics/` (question 4).
- On a synthetic stand, amendment 4's rule stands: the module's sessions read them, and an acceptance
  run copies what it cites into its evidence.

#### 6 · What the log says

Counts and codes only. Every line carries `operation=` as `_trace` writes it. Every block name fits
the relay's `[A-Z_]{1,32}`, and every code fits `[A-Za-z][A-Za-z0-9_]{0,29}`.

- **`HARNESS_DIAGNOSTICS_MODE`** (24 characters). Logged once per start from `door.start`, with the
  function `start` and the service's `service_operation`, on every instance.
  - `mode`: `off`, `synthetic_14d`, or `owner_1d` … `owner_7d`;
  - `reason`: `-`, `layer`, `owner_days_profile` or `owner_days_invalid`;
  - `layer`: the resolved layer, or `-`.
- **`HARNESS_DIAGNOSTICS_PRUNED`** (26 characters). Logged each time the writer or the sweep prunes an
  existing folder, with `mode`, `prunes` (epoch folders deleted), `kept` (epoch folders left), `bytes`
  (bytes left) and `layer`.
  - The sweep logs with the function `diagnostics_sweep` and the `service_operation`.
  - The writer logs with the describe's own function and operation, as `HARNESS_DIAGNOSTICS_KEPT` does
    today.
- **`HARNESS_TRANSCRIPT_KEPT`** (23 characters). Logged once per Harness call while the writer
  writes, at the call's end:
  - `call` (K) and `role` (`generation`, `segment`, or a pass role of the passes' specification);
  - `harness_attempt`, when an attempt is open;
  - `rows` and `bytes`;
  - `outcome` (`ok`, the call's failure code or `failed`);
  - `check`: `-`, `transcript_capped` or `write_failed`.
- **`HARNESS_DIAGNOSTICS_KEPT`** does not change. Its `files` and `bytes` include the attempt's
  transcript files. When the writer does not write, it logs `files=0 bytes=0 reason=<code>`, with the
  reason codes of part 1 or `write_failed`.
- `HARNESS_LEAD_INPUT files=` lists `transcript.on:0` when the observer is armed.
- No line holds a path, a file name of the folder, a value of the variable other than through `mode`,
  or any text of a transcript.

The new codes are:
- `owner_days_profile` (18 characters) and `owner_days_invalid` (18);
- `transcript_capped` (17);
- `generation` and `segment`;
- the mode values, at most 13 characters.

`tests/fixtures/host_vocabulary.json`, `PipelineProcess.ts` and the web app do not change.

#### 7 · The launch entry of the deployed instance (the orchestrator's change)

The build changes none of this. After the build is accepted (AC-81 to AC-87) and on the owner's
word, the orchestrator changes the deployed instance's entry in the launch configuration:
- **one change:** in the `export` list of its line, right after `MEMORY_OS_DSH_PILOT_CAP_USD=2.00`,
  add `MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS=7`;
- everything else unchanged, `umask 077` and `MEMORY_OS_DSH_PROFILE=owner` included. The entry's
  clearing loop unsets every `MEMORY_OS_*` first, so the value comes only from this line.

**After the restart** from the entry:
- The start lines show `HARNESS_DIAGNOSTICS_MODE mode=owner_7d reason=- layer=owner`.
- After the first Harness describe of his own file, the evidence records only:
  - `HARNESS_DIAGNOSTICS_KEPT` with `files` above 0;
  - one `HARNESS_TRANSCRIPT_KEPT` per Harness call, with `rows` above 0;
  - the counts of folders not 0700 and of files not 0600 under `$W/data/mdfy-pipeline/diagnostics`,
    both 0;
  - the count of files under `$W/dsh-home`, which is 0.
- Nothing in the folder is opened.

The 7 days hold while the instance runs. When it is stopped, the older files go at its next start.

**The way back** is to remove the variable and restart. The mode is then `off`, and the sweep deletes
the rest within 7 days. Deleting at once is the owner's word.

#### AC-81 · The opt-in answers by the table, and a bad value turns the writer off

- **Verified by:** `tests/test_harness_amendment12.py`, offline, with `diagnostics_mode` and with
  `run` driven by scripted workers, invented sources and invented keys.
- **Passes when:**
  - Every row of part 1's table gives its mode and reason. The cases cover the layers `synthetic`,
    `owner`, `customer`, `None` and `"unknown"`, and the profiles absent, `synthetic`, `owner`,
    `Owner` and `""`.
  - Each of the values `""`, `0`, `8`, `07`, `7.0`, ` 7`, `7 `, `+7`, `-1` and `seven` gives `off` /
    `owner_days_invalid`. Each of `1` to `7` gives `owner_<N>d`.
  - With the variable absent and a `generate` double that streams no rows, `run` writes today's files
    on every layer. On the synthetic layer it also writes one `harness-call-<K>.jsonl` per call, with
    only its first and end rows. Amendment 4's diagnostics tests pass unchanged.
  - With a refusal:
    - no `diagnostics` folder is made;
    - each attempt logs `files=0 bytes=0` with the reason;
    - no `HARNESS_TRANSCRIPT_KEPT` is logged;
    - the published note is byte-equal to the run without the variable.
- **Trace:** The table as run, case by case.

#### AC-82 · Under the opt-in, every Harness call leaves a private transcript beside today's files

- **Verified by:** The same file. Several invented sources are run under `owner` / `owner` / `7`
  through `run`. A scripted `generate` feeds its sink invented worker and broker rows. The runs
  include:
  - a first attempt whose proposal is refused with findings, then a repair;
  - a structured source whose window segmenter calls `generate`;
  - a call that raises before any row (`harness_input_limit`);
  - a call that raises after some rows (`harness_timeout`).
- **Passes when:**
  - Each attempt folder holds the files the same run writes on the synthetic layer, and one
    `harness-call-<K>.jsonl` per Harness call made in it. `K` runs 1, 2, … over the epoch. The refused
    attempt holds `proposal.json` and `findings.json`.
  - Each transcript has the first row, the fed rows in order (a `carrier_proposal` as its byte count),
    and the end row with its outcome:
    - `ok`;
    - `harness_input_limit`, with 0 rows;
    - `harness_timeout`, with the rows fed before the raise.
  - The segmenter's calls have files of role `segment`.
  - Every call of `generate` in the run received a `transcript` sink: the double counts the calls
    with and without one, and the second count is 0.
  - Every folder under `diagnostics` is 0700 and every file 0600, with the test's umask set to 022.
  - Per attempt, `HARNESS_DIAGNOSTICS_KEPT`'s `files` and `bytes` equal the folder's count and total.
    Per call, `HARNESS_TRANSCRIPT_KEPT` has `call`, `role`, `rows`, `bytes` (equal to the file's
    size), `outcome` and `check=-`.
  - A file that passes the cap (lowered by the test) stops growing and logs
    `check=transcript_capped`.
  - A write failure logs `check=write_failed`, and a sink that fails leaves the published note
    byte-equal.
  - Nothing is written outside `<instance>/diagnostics/harness/`. A watched `DSH_HOME` and `TMPDIR`
    stay empty.
  - The invented key occurs in no kept file.
- **Trace:** The tree of modes and sizes, and the call lines.

#### AC-83 · `generate` hands over every row and changes nothing else; the observer's armed rows are bounded

- **Verified by:** The same file.
  - `generate` is run against a scripted `docker`, as amendment 11's tests do. Its worker prints
    invented `dsh --json` rows, `carrier_observe` and `carrier_transcript` rows and a
    `carrier_proposal`, and its broker prints invented rows.
  - The observer module is run under `node`, when it is on `PATH`, with a fake `ctx` and invented
    events. The case is skipped without `node`, and the evidence says whether it ran.
- **Passes when:**
  - With a sink, every worker row and every broker row (those of `_wait_broker`, the loop and
    `_drain_broker`) reaches it once, in order, and `generate`'s return value and log lines equal a run
    without a sink.
  - A deadline that falls mid-stream ends the call `harness_timeout` exactly as without a sink. The
    sink holds every row read before it.
  - With a sink, the bundle adds only `transcript.on`, and an input at the archive's limit is not
    refused. Without one, the bundle is today's.
  - Every `docker` argument list of `generate` and `review` is identical with and without a sink.
    Amendment 11's frozen-flags test passes unchanged. `WORKER` is unchanged.
  - The observer, unarmed, prints exactly today's rows for the same events.
  - The observer, armed:
    - adds one `carrier_transcript` row per listed event, for a child's session as for the lead's;
    - cuts a 100 KiB string to 64 KiB, at a whole character, with `truncated`;
    - replaces the data of an event whose line would pass 512 KiB with `{}` and `truncated`;
    - skips an event it cannot serialize;
    - never prints a line over 512 KiB.
  - `_Progress.receive` gives the same measures with and without `carrier_transcript` rows.
- **Trace:** The cases and their rows.

#### AC-84 · Kept files are deleted after their days, within the cap, by the writer and by the sweep

- **Verified by:** The same file. Invented epoch folders have their modification times set back,
  files first and folders last. The sweep's interval is shortened by the test.
- **Passes when:**
  - Under `owner_7d`, an epoch folder 7 days and 1 hour old is deleted and one 6 days 23 hours old is
    kept, by the writer's prune and by the sweep. Under `owner_1d`, the limit is one day.
  - Over the cap (lowered by the test), the oldest go first until the total fits.
  - `door.start` runs the sweep at start and again after the interval, with no describe:
    - it logs `HARNESS_DIAGNOSTICS_MODE` once;
    - it logs `HARNESS_DIAGNOSTICS_PRUNED` per round with `operation=` the service's, and only when
      the folder exists.
  - Setting `stopping` ends the sweep's thread within the test's timeout. A round that raises (a
    folder made unreadable by the test) is followed by the next round.
  - On an owner instance with the variable removed or invalid, an existing folder is pruned at 7 days,
    and a missing folder is not created.
  - On a synthetic instance carrying the variable, an existing folder is pruned at 14 days.
  - On a synthetic instance without it, the writer keeps 14 days and 256 MiB, as today.
- **Trace:** The folders before and after, with their ages.

#### AC-85 · The log holds counts and codes only, and the relay passes it

- **Verified by:** The same file. The runs of AC-81 to AC-84 use sources and streamed rows that hold
  marker strings found nowhere else.
- **Passes when:**
  - The markers, the invented key, every file name of the folder and every path occur in no captured
    line.
  - Every captured line passes the relay's key check (`vocabulary_problems` finds nothing) and carries
    `operation=`, with no `RELAY_DROPPED`.
  - The new block names are at most 32 characters, and every logged code fits
    `[A-Za-z][A-Za-z0-9_]{0,29}`.
  - `tests/fixtures/host_vocabulary.json` is unchanged.
- **Trace:** The count of captured lines and of marker hits (0).

#### AC-86 · Nothing else changes

- **Verified by:** The full test suite of the module, and a diff against a baseline of copies and
  SHA-256 values taken when the build starts. Any change by another session is shown apart, as in
  amendment 11's AC-79.
- **Passes when:**
  - Every earlier test passes unchanged, including:
    - amendment 4's diagnostics tests;
    - amendment 11's AC-78 (owner layer without the variable: `files=0`, `reason=layer`, no folder);
    - the frozen flags.
  - The diff touches only the files of the scope.
- **Trace:** The test counts and the diff's file list.

#### AC-87 · On a local stand under the profile `owner`, invented files leave private transcripts that the sweep deletes

- **Verified by:** One live run by a Verifier that did not build this amendment, with its model named
  in the evidence. Invented files only.
  1. **The stand.** The orchestrator stops the local stand, after checking that no other
     session is using it, and makes a fresh stand folder outside the repository.
     Its invented models file has:
     - `layer = "owner"`;
     - only the two Harness jobs of amendment 11 part 8;
     - one egress rule: the OpenRouter provider, `text` and `transcripts`, layer `owner`, the Flash
       model, `sources = "all"`, `recorded = "Invented files only: SPEC-081 amendment 12 live check
       on a local stand, 2026-12-08"`;
     - the key by the same file reference as the stand's present file.

     `config check` must exit 0 with layer `owner`.
  2. **The entry.** A temporary launch entry for a local stand is a copy of
     the local stand with these changes:
     - `S` is the new stand;
     - `MEMORY_OS_DSH_PROFILE=owner`;
     - `MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS=7`;
     - `DOCKER_HOST` and `DOCKER_CONTEXT` are unset;
     - `umask 077` comes before the `mkdir`.
  3. **Before the start**, plant two invented epoch folders under
     `$S/data/mdfy-pipeline/diagnostics/harness/`: `old-0`, set back 8 days, and `recent-0`, set back
     6 days. Each holds `a1/x.json`, an invented file. Modes are 0700 and 0600. Set the times with
     `touch -t` on the file first, then on `a1`, then on the epoch folder, so that no newer time is
     left inside.
  4. **The files.** Make two invented files of the persona Dauren Alzhanov, each with a marker `a12m`
     and 12 random hex digits, and check them with the forbidden-strings check (the list kept outside the repository): 0 hits:
     - `a12-check-1.md`, a short Markdown note;
     - `a12-check-2.docx`, long enough for at least two reading windows and under 64 KiB of
       Markdown, so that the long overlay with subagents is in play.

     Place them in the stand's watched folder. Wait until each is final.
  5. **The refusal.** Restart from a copy of the entry with
     `MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS=8`. Place a third short invented file, `a12-check-3.md`.
  6. **The cost.** Estimate, recorded before the first paid call: USD 0.03 to 0.07 a file, about
     USD 0.10 to 0.25 for the three. A guard over the receipts stops the run at USD 0.50.
- **Passes when:**
  - **First start:**
    - `HARNESS_DIAGNOSTICS_MODE mode=owner_7d reason=- layer=owner`;
    - a `HARNESS_DIAGNOSTICS_PRUNED` from `diagnostics_sweep` with `prunes=1`;
    - `old-0` is gone and `recent-0` is present.
  - **Files 1 and 2:**
    - each logs `HARNESS_HANDOFF_VERIFIED layer=owner` and ends published or refused with its code;
    - each Harness call logs `HARNESS_TRANSCRIPT_KEPT` with `rows` above 0, `outcome` and `check=-`;
    - its file exists with that size;
    - each attempt's `HARNESS_DIAGNOSTICS_KEPT` `files` and `bytes` match its folder;
    - an attempt that was refused holds `proposal.json` and `findings.json`.
  - **Privacy on disk:**
    - every folder under `$S/data/mdfy-pipeline/diagnostics` is 0700 and every file 0600;
    - `$S/dsh-home` holds 0 files;
    - no file outside that folder holds a marker (a `grep -rl` count over `$S/logs`, `$S/tmp` and
      `$S/dsh-home`: 0).
  - **The transcript shows what the model did.** Per generation call, read by the Verifier (invented
    data):
    - the lead's `thinking`, `text`, `tool_call` and `tool_result` rows are present;
    - the `carrier_transcript` `tool/call` events, counted per tool and per lead or child, equal
      that call's `tool_calls_lead` and `tool_calls_child` (`HARNESS_ATTEMPT_MEASURED`);
    - when `fanout_subagent` or `fanout_subagent_fork` is above 0, a child session's
      `assistant/message` events are present;
    - the count of `assistant/message` events across sessions matches the broker's generation
      requests of the call, every difference explained by an `llm/retry` row or a refused request in
      the same file;
    - the file's marker occurs in the transcript.

    These counts are the check that the unattested rows match the trusted broker.
  - **The log:**
    - the markers occur 0 times in the module's log and in `$S/logs/server.log`;
    - there is no `RELAY_DROPPED`;
    - every new line passes the relay.
  - **The refusal (step 5):**
    - the start logs `mode=off reason=owner_days_invalid`;
    - file 3's attempts log `files=0 bytes=0 reason=owner_days_invalid`, with no
      `HARNESS_TRANSCRIPT_KEPT`;
    - no epoch folder is made for file 3;
    - file 3's note is published as without the variable.
  - **Spend:** under the guard, listed per file.
- **Evidence** (invented data only): the start lines, the per-call and per-attempt lines, the modes
  and sizes, the counts above, the marker counts, the spend, and copies of the kept folders.
- **After the run:** remove the temporary entry, and start the local stand again if it was running.
  The stand folder stays as evidence.

#### Scope of amendment 12

- **Where it is built.** In the code (`apps/mdfy-pipeline/`), on amendment
  11 as built, as amendment 11 was.
- **Beside SPEC-093.** SPEC-093's build in the working copy touches two of the same files:
  - `harness_enrich.py`: imports; lines 196–205 and 392; a new `Keeper.epoch_put` after `put`
    (line 982); `run`'s signature and lines 1093–1160 and 1624;
  - `harness_worker.py`: imports, `MAX_STRUCTURE_SECONDS`, and a new `structure` at the end.

  This build touches other lines of those files, listed below. The hunks next to theirs are
  `Keeper`'s, around their `epoch_put`, and `run`'s segmenter call (line 1576). It is built after
  SPEC-093 lands in the main copy, or on a copy whose merge is checked against it. `epoch_put` needs no
  change, and `structure` gets no sink.
- **Beside the passes' specification.** It builds its passes on `keeper.harness_call` (part 4). Whichever lands
  second calls `generate` through it.
- **May change** (paths under `apps/mdfy-pipeline/`):
  - `src/memory_os/harness_enrich.py`:
    - the diagnostics block (lines 867–992): `diagnostics_mode`, `OWNER_RETENTION_BYTES`,
      `SWEEP_SECONDS`, `DIAGNOSTICS_LOCK`, `sweep`;
    - `Keeper.__init__`'s mode and prune, the new `Keeper.harness_call`, and the
      `HARNESS_DIAGNOSTICS_PRUNED` line;
    - in `run`, the `generate` call (lines 1589–1592) and the segmenter call (line 1576) wrapped in
      `keeper.harness_call`.
  - `src/memory_os/harness_worker.py`:
    - `OBSERVER`'s armed branch;
    - `_archive`'s `transcript` argument (lines 1060–1090);
    - `generate`'s `transcript=None` keyword, with one call at the worker loop's `state.receive` and
      one at the top of `receive_broker`.
  - `src/memory_os/door.py`: in `start` (line 176), one call of `harness_enrich.sweep` with
    `self.stopping`, which logs `HARNESS_DIAGNOSTICS_MODE`.
  - New `tests/test_harness_amendment12.py`, with any fixtures under `tests/fixtures/harness_a12/`,
    invented data only.
  - `docs/architecture/MAP.md`: the Harness row (the variable and the transcript). Module `AGENTS.md`:
    one sentence under the Harness's settings. Both files hold other sessions' uncommitted changes,
    which are kept.
- **The orchestrator's, not the build's:** the launch entry of part 7, and AC-87's stand, its models
  file and its temporary entry.
- **Must not change:**
  - `Diagnostics`, `door_steps.py`, `model_config.py`, `harness_broker.py`, `harness_validation.py`
    and `harness_structured.py`;
  - `IMAGE`, every container flag and mount, `WORKER`, `OVERLAY` and `LONG_OVERLAY`, `EXPORT` and
    `BRIDGE`;
  - `_Progress`, `_Pipe`, `review`, and `generate`'s loop, guards and result;
  - the budgets, the prompts, the route, every refusal code of the describe, the note format;
  - the fixture, the server, the web app, search and the graph;
  - the local stand, its models file and the instance's models file;
  - notes already published.
- **Size:**
  - about 100 to 140 source lines: `diagnostics_mode` about 20; `Keeper` about 40 with
    `harness_call`; `sweep` with its lock about 30; the log lines about 6; the observer's branch about
    30 lines of JavaScript; `_archive` 2; `generate` 6; `door.start` 2;
  - about 350 to 450 test lines;
  - AC-87: about one hour, about USD 0.10 to 0.25.

#### Open questions of amendment 12

1. 2026-12-08 · [non-blocking] **The transcript on the synthetic layer too.** Part 2 keeps it wherever
   the writer writes. That is one rule, and the stands where his defects are reproduced get the same
   view. The cost is a few MiB per call on a stand, within the 256 MiB cap. Default: yes. The other way
   is a one-line condition on the mode.
2. 2026-12-08 · [owner, non-blocking] **The raw upstream requests.** He asked for "every model request
   and answer". The transcript holds every answer and every tool result. Each request is the history
   up to that turn plus `prompt.txt` and the overlay. Keeping the broker's raw request bodies too would
   repeat the transcript once per turn, which grows quadratically, and would change the broker.
   Default: the transcript without raw request bodies. Ask him only if a kept transcript turns out not
   to show what the model saw.
3. 2026-12-08 · [non-blocking] **The 1 GiB cap and 32 MiB per call** are chosen without a measurement.
   At the cap the oldest go first, so in a heavy week a folder may go before its 7 days. AC-87 records
   the real sizes. Default: 1 GiB and 32 MiB.
4. 2026-12-08 · [owner, non-blocking] **Copies past 7 days.**
   - A copy of `$W/data`, by a manual backup or Time Machine, keeps the diagnostics longer than 7
     days. Default: a manual backup leaves out `mdfy-pipeline/diagnostics/`.
   - Whether to exclude the folder from Time Machine is his word, since that changes a system setting.
   - A stopped workspace deletes nothing until its next start (part 4). Default: accept.
5. 2026-12-08 · [non-blocking] **A bad value does not stop the service.** Part 1 turns only the writer
   off and says so at start and per attempt. Refusing the start would stop his Enrich over a
   diagnostics setting. Default: do not refuse.
6. 2026-12-08 · [non-blocking] **The observer's full rows (part 3).** Without them, the transcript has
   the lead's rows only, with strings cut at 8 KiB, and no child's turns. That would lose most of a
   long file's work under product decision 370. Default: keep part 3. It runs only when armed, and
   unarmed it prints today's rows.
7. 2026-12-08 · [non-blocking] **The event types and their data** are taken from the Harness's local
   source checkout (`json-stream.ts`, the observer's existing types), not from the pinned package.
   AC-87 checks them on the pinned `dsh`. If a type is named otherwise there, part 3's list is
   corrected before AC-87, and the spec records it.

#### Verifier reading of amendment 12 2026-12-08

Read by a Verifier that did not write the amendment (Claude Opus 5.5), against the main copy
(`apps/mdfy-pipeline/`): `harness_enrich` (`Diagnostics`, `_tree_mtime`, `prune`,
`_private_dir`, `Keeper`, the `keeper.put` calls and the `generate` call in `run`), `harness_worker`
(`OVERLAY`, `OBSERVER`, `BRIDGE`, `EXPORT`, `WORKER`, `_reserve`, `_Progress`, `_Pipe`, `_run`, `_archive`,
`_container`, `generate`, `review`), `harness_broker._bootstrap`, `harness_structured.segment_protected_windows`,
`door.start` and `_trace`, `door_steps._describe_harness`, the server's `PipelineEnvironment.ts` and
`PipelineProcess.ts` relay, `tests/fixtures/host_vocabulary.json`, amendment 4's and 11's diagnostics tests;
the Harness source checkout (`packages/bundle/base/cordis.patch.yml`, `packages/bundle/headless/src/json-stream.ts`,
`packages/spill/spill-local/src/`); the SPEC-093 build's diff; and the two
launch entries by their structure only. No code, server, container or model was run.

**Verdict: blocking defects. The status stays `draft`.**

**Confirmed.** Every line reference of "What was checked" matches the main copy (`Keeper` 923–992, `__init__`
927–950, `close` 984–992, `prune` 895–912, `Diagnostics` 873–880, the `keeper.put` calls 1170–1798,
`WORKER` 370–384, `--rm` at 1094, `DSH_HOME=/work/dsh` and the 64 MB tmpfs at 1169–1171, `_Progress.receive`
730–781, `OBSERVER` 129–226, `_Pipe.rows` 858–894, `_archive` 1060–1090, `door_steps` 815–816, `door.start`
176, `PipelineEnvironment.ts` 27, `session-log-deepseek` at `OVERLAY` line 44, the checkout's
`session-persistence-jsonl` root at `cordis.patch.yml` 136). Spill roots are `mkdtemp` folders
`dsh-spill-XXXXXX` under `tmpdir()`, i.e. `/work`, and are not removed at exit. The key forms of every
logged key are as stated (`mode`, `reason`, `layer`, `check` code; `bytes`, `kept`, `prunes`,
`transcript_bytes`, `harness_attempt` counter; `files` tally_or_count); no key is reserved; the relay's code
form accepts `-`; block names are 24 and 26 characters; every new code is at most 18. The opt-in table is
complete and ordered, and `diagnostics_mode` agrees with `_reserve`'s profile reading. The new `WORKER`
keeps `dsh`'s exit status and today's export order. A part of 384 KiB of tar bytes is 512 KiB of base64,
inside `MAX_LINE`. The worker holds only the placeholder key; the real key stays in the broker's control
line. `Keeper.put` and `_private_dir` give 0600 and 0700 whatever the umask. The SPEC-093 hunks are where
the scope says, and this build's hunks do not overlap them. The launch entries have the structure part 7
and AC-87 assume.

**Blocking.**

1. **The export can change a describe result** (part 3, lines 11342–11395; the "never" of part 1, line
   11291, and of amendment 4 part 6). The session export runs inside the attempt's deadline, after the
   proposal line: `generate`'s loop calls `_guard` until the worker exits (`harness_worker.py` 1182–1192),
   so a `session.py` still printing when the deadline falls raises `harness_timeout` and loses a proposal
   that today would be checked. Two ways reach it: an attempt that ends near its deadline (the export of up
   to 48 MiB read and 16 MiB sent takes seconds), and a `session.py` that blocks. The agent runs with
   `workspace-write` in `/work`, so it (or a source that injects instructions) can make a FIFO under
   `/work/dsh/sessions/` or a spill folder; "opened with `O_NOFOLLOW`" (line 11364) does not stop `open`
   from blocking on a FIFO until the deadline. **Must change:** (a) `session.py` opens each file with
   `O_RDONLY | O_NOFOLLOW | O_NONBLOCK`, keeps it only when `fstat` says regular (as `EXPORT.read_regular`
   does), and stops itself after a fixed number of seconds with `carrier_session_refused: failed`;
   (b) the amendment states how a deadline or a broker exit that falls during the session rows leaves the
   attempt as it would be without the export. One way: the worker prints its status line (for example
   `{"carrier_worker_exit": N}`) after `export.py` and before `session.py`; once that line and the
   proposal row are in, a deadline removes the container, the sink gets `session_missing` or
   `session_incomplete`, and `generate` goes on with that status as today. Or the amendment may record that
   the export can cost an attempt near its deadline, as an owner question, since it departs from
   amendment 4's rule. (c) An AC case for each: a FIFO in the session tree, and a deadline that falls
   between the proposal row and the session end. (d) The scope adds the parts of `generate`'s loop and
   `_Progress` this needs.
2. **A claim about today's code is wrong, and open question 6 rests on it** (line 11237). "No text of a
   turn reaches the host" is false. `dsh --json` writes `text` and `thinking` rows with the lead's answer and
   reasoning, `tool_call` rows with the parsed `input`, and `tool_result` rows with the `result` text
   (`packages/bundle/headless/src/json-stream.ts` 274–310). They reach `_Pipe.rows` and are parsed, and
   `_Progress.receive` drops them. They do not reach the log. So the lead's turns are already in the host's
   hands as they stream, also for an attempt the deadline ends. **Must change:** correct the sentence to
   "the host keeps and logs none of it", and revisit open question 6: either keep the lead's received rows
   (for every attempt, or at least when the session export is missing) in the attempt folder, or say why
   not. The children's sessions and the spill files still need the export.
3. **The part size is ambiguous, and one reading contradicts the limits** (line 11371). "base64 of at most
   384 KiB" read as 384 KiB of base64 text carries 288 KiB of tar a part, so 48 parts hold 13.5 MiB, not
   the 16 MiB that line 11368 allows. **Must change:** "each part carries at most 384 KiB of the tar's
   bytes (at most 512 KiB of base64)", and the host checks the end's `parts` against the count received.

**Not blocking; correct with the above.**

4. The sentence on SPEC-093 (lines 11397–11398) is wrong in its reason. SPEC-093's structure calls go
   through a new `harness_worker.structure` (a trusted single-call carrier like `review`, the working copy
   `harness_worker.py` 1256ff), not through `generate`, and carry no Harness session. `segment_protected_windows`
   is the structured route's window segmenter (`harness_enrich.py` 1576), a real Harness session that
   gets no sink. Its session is then not kept. Say so as a choice, or pass the sink there too.
5. When `generate` raises before its `try` (`_guard`, `_docker`, `_archive`'s `harness_input_limit`,
   `_reserve`), or an attempt makes no `generate` call, the sink is never called and part 6 gives no
   `check` value. Name the default (for example `session_missing`), and reset the transcript state in
   `Keeper.open`.
6. Part 3's `session_incomplete` row (line 11393) leaves out parts that arrive with no end, and a refusal
   after parts. Add them.
7. The sweep's lines need an `operation` field, or the relay drops them (`PipelineProcess.ts` 280). Name it
   (the service's `service_operation`) and the function name (`[a-z_]{1,32}`). Say that the sweep catches
   every error and keeps going, that it ends with the door's `stopping` event rather than sleeping an hour,
   and that it logs `HARNESS_DIAGNOSTICS_PRUNED` only when the folder exists. Say whether `sweep` runs
   without a models file (part 4 says "any layer but `synthetic`", part 6 says "on an instance with a models
   file").
8. Deletion "after 7 days" holds only while the service runs. A stopped service keeps the files until its
   next start. Say so in part 7 and in question 4.
9. AC-81's third bullet (line 11493) says the variable-absent run writes "exactly the files it writes
   today, on every layer". On the synthetic layer, part 2 adds `harness-session.tar.gz` with a real worker.
   Qualify it: with a `generate` double that does not call the sink.
10. AC-87 step 3 (line 11612) must set the file's modification time first and the folder's last, or
    `_tree_mtime` sees a recent file and `old-0` is not deleted.
11. The transcript is the session as the sandbox left it. The agent can write under `/work/dsh` and
    `/work/dsh-spill-*`, so it is not attested. Say so in part 2. AC-87's count comparison is the check.
12. A synthetic stand that carries the variable (part 1, line 11288) neither writes nor prunes, and its
    existing folders are not deleted while the variable is set. Accept it in words, or let the sweep run there
    with 14 days.

#### Answer to the reading of amendment 12 2026-12-08

The amendment was revised in place, on the design that finding 2 opened: the transcript is written on
the host from the rows each Harness call already streams. Product decision 370 (a free draft, then
review passes) came the same day, and its own text says that every pass's transcript is kept. So the
transcript is tied to the Harness call (`keeper.harness_call` around `generate`), not to the attempt
loop.

**Blocking findings:**
1. **Resolved by removal.** There is no `session.py`, no change to `WORKER`, and no step after the
   agent ends. The transcript is written as rows arrive, inside the loop that already reads them, so
   it adds no time to a call. A call that the deadline ends keeps what it streamed (AC-82, AC-83). No
   file inside the container is opened, so a FIFO cannot block anything.
2. **Corrected.** "What was checked" now says that the lead's `text`, `thinking`, `tool_call` and
   `tool_result` rows reach the host, cut at 8 KiB a string, and that the host keeps and logs none of
   them. They are the base of the transcript. Children's turns and longer strings come from the
   observer's armed rows (part 3, question 6). Part 2 lists what the transcript lacks compared with the
   session files (spill files, strings over 64 KiB, unlisted event types, what follows a forced
   removal, raw requests, the persisted format). None of these is essential to see what the model did,
   so the export is not kept.
3. **Resolved by removal.** There are no parts.

**Not blocking:**
4. Corrected. SPEC-093's `structure` is a trusted single call and gets no sink. The window segmenter's
   `generate` calls are Harness sessions, and they get their own transcript files (role `segment`)
   through a wrapper, with `harness_structured.py` unchanged.
5. The call's file is created on entry to `keeper.harness_call`, before `generate` runs. A call that
   raises before its `try` therefore has a file with 0 rows and its outcome code (AC-82). An attempt
   with no Harness call has no file and no `HARNESS_TRANSCRIPT_KEPT`. The per-call line replaces the
   per-attempt `transcript_bytes` and `check`, so `HARNESS_DIAGNOSTICS_KEPT` does not change.
6. Gone with the parts.
7. Part 6 now gives:
   - the sweep's lines: `operation=` the service's, the function `diagnostics_sweep`, logged only when
     the folder exists;
   - every error of a round caught;
   - the end on the door's `stopping` event (`stopping.wait`).

   The sweep runs on every instance, with or without a models file. `HARNESS_DIAGNOSTICS_MODE` is
   logged on every instance too.
8. Part 4, part 7 and question 4 say that deletion holds while the service runs, and that a stopped
   service deletes at its next start.
9. AC-81 is qualified: with a `generate` double that streams no rows. It also names the one extra file
   per call on the synthetic layer.
10. AC-87 step 3 sets the file's time first, then `a1`, then the epoch folder.
11. Part 2 says the transcript is not attested. AC-87 compares its counts with the trusted broker's
    requests and the measured tool calls.
12. The sweep prunes a synthetic stand's folder at 14 days whatever the mode, so a stand that carries
    the variable by mistake does not keep its folders forever (AC-84).

#### Verifier reading 2 of amendment 12 2026-12-08

Read by the same Verifier as the first reading (Claude Opus 5.5), against the main copy
(`apps/mdfy-pipeline/`), the Harness source checkout (`packages/bundle/headless/src/json-stream.ts`,
`packages/llm/llm/src/assistant-stream.ts`, `packages/subagent/`), the SPEC-093 build, and
product decision 370. No code, server, container or model was run.

**Verdict: no blocking defect. The status is `ready`.**

**The first reading's findings.**
- Blocking 1–3 are closed. There is no step inside the container after the agent ends, no file inside it is
  opened by the host, and there are no parts.
- Non-blocking 4–12 are handled as the answer says.

**Confirmed.**
- **Line references.** Every line reference of "What was checked" and of the scope matches the main copy and the
  checkout. This includes `json-stream.ts` 16 and 19 (8 KiB a string, 32 KiB a line, `final` exempt) and 258
  (the lead's session only), `door.py` 118–122 and 151, `PipelineProcess.ts` 280, and `run`'s calls at 1576
  and 1589–1592.
- **Subagents run in the same process.** The long overlay's `spawn` provider is `subagent-spawn-in-process`,
  so the observer's 512 KiB lines come from the one process that writes `dsh`'s rows, and they do not
  interleave with them.
- **Broker rows.** In the generation role they hold counts, codes and the provider, never text or the key
  (`harness_broker.py` 303, 334, 349). Every broker row passes through `receive_broker`: in `_wait_broker`,
  in the loop and in `_drain_broker` (`harness_worker.py` 1165, 1185, 1191, 1219; defined at 1132). So one hook at its top
  sees them all.
- **`_Progress.receive` ignores `carrier_transcript`** (`harness_worker.py` 730–781: no branch matches it),
  and the armed lines stay under `MAX_LINE`.
- **Relay forms.** `role`, `outcome` and `check` are `code`; `rows` and `call` are `counter`. The new block
  name `HARNESS_TRANSCRIPT_KEPT` is 23 characters.
- **Product decision 370's requirement is buildable.** A pass is a `generate` call inside
  `keeper.harness_call`. The `calls/` placement covers a route without attempts, and AC-82's count of calls
  without a sink applies.

**Not blocking; for the build.**
1. **The hand-over must not mutate the row** (part 4, lines 11448–11451). The row given to `state.receive` stays
   the object `_Pipe.rows` parsed. The `carrier_proposal` byte count is a new object, made in the sink or
   from a copy. `harness_call`'s exit writes the end row and then lets the call's exception pass unchanged:
   it never returns true. AC-83's equality of return values catches the first; AC-82 also needs one opted-in
   run with a double whose published note equals the same run without the variable.
2. **"Nothing is added to the call's time"** (line 11220) is too strong. The host writes each row inline in
   the loop, and the armed observer serializes inside the container. Both are small, and neither touches a
   guard or the deadline. Say "adds only the time to serialize and write rows".
3. **The armed rows of `assistant/message` carry `data.stream`**, the packed copy of the same text, reasoning
   and tool-call arguments (`assistant-stream.ts`, `AssistantStreamRecord`). This about doubles each message
   row and brings it nearer the 512 KiB rule, which would replace the whole `data`, the message included,
   with `{}`. The worker's `maxTokens` of 16384 keeps a step under that today. Recommended: drop `stream`
   from the armed copy (keep `message` and `usage`), and before falling back to `{}`, retry with a smaller
   string cap.
4. **The armed branch should be a second `ctx.on("session/event", …)` listener**, registered only when
   `transcript.on` exists, with its own `try`. Today's listener returns early for types outside its set
   (`OBSERVER`, `events.has`), and `assistant/message` is not in that set. A separate listener keeps today's
   rows byte-identical and cannot skip one.
5. **`HARNESS_LEAD_INPUT files=` will not list `transcript.on:0`** (part 6, line 11533). `_tally` drops zero
   counts (`harness_worker.py` 618). Correct the line, or leave it out.
6. **The agent can see the empty `/work/inputs/transcript.on`.** On the synthetic layer it is there on every
   run, since the writer writes there. Nothing names it in the prompt. Say so beside part 3's arming, since
   the inputs the agent sees change.
7. **"The attempt folder open at the call"** (part 2, line 11341) needs a definition. `Keeper.close` does not
   clear `attempt_dir` today (`harness_enrich.py` 984–992). Today's `run` makes no Harness call between a
   `close` and the next `open`, but a pass route might. Have `close` clear the open attempt (and add `close`
   to the scope), or define "open" as between `open(N)` and `close(N)`.
8. **A pass role of product decision 370 must fit the code form**, like `generation` and `segment`, or the
   relay drops its line. Another worker function used for a pass must arm the observer and hand over the
   worker and broker rows as `generate` does, not only accept the keyword.
9. **AC-87, `assistant/message` against the broker's requests** (line 11759). Compaction summaries are
   upstream requests with no committed message (`requests_compaction`). Add them to the explained
   differences. The lead's `thinking` rows are present only when the model returned reasoning. Say "when
   present", or check one row of `thinking` or `text`.
10. **Part 2's `rows` and `R`**: say whether they count the first and end rows. AC-81 says "only its first and
    end rows", and AC-87 says "`rows` above 0".

### Amendment 13, a page over the raster limit is read at a reduced size 2026-12-15

[SPEC-117](SPEC-117-a-pdf-page-larger-than-the-raster-limit-is-read-at-a-reduced-size.md) (task
[T-154](../../tasks/done/T-154-a-large-pdf-page-gives-a-note.md)) changes what amendment 10 says of
`pdf_raster_limit`; the text above is kept as it was decided.
- The hold table's row for `pdf_raster_limit` ("Large page formats", "Kept") no longer holds a file for an
  oversized page: the route reads a copy of the PDF in which each such page is scaled until one render
  fits, and holds `pdf_raster_limit` only when that copy cannot be built or still does not fit (its `copy`
  fact: `unbuilt`, `over_limit` or `over_input`).
- The acceptance items "an A3 PDF: `pdf_raster_limit`" and "Still held: … the A3 PDF (`pdf_raster_limit`)"
  now read: an A3 PDF converts from the reading copy and its note's locations are in the original's points
  (SPEC-117 AC-1 to AC-4); the 129-page PDF is still held `pdf_page_limit`.
- `pdf_geometry`, the window account, `pdf_book_limit` and the worker's raster guard are unchanged; they
  are judged on the PDF the worker reads.

### Changelog

- 2026-12-07 · Part A: probe results and build values recorded (whole overlay rows and an
  activation check, the pruner disabled for long sources, prompt facts of P1 and P2, usage fields,
  reservation at listed prices from configuration, non-retryable permanent stops, observer
  events); part A's settings, request-cap, session and measurement passages, AC-12, AC-15, AC-18,
  the scope and one open question changed in place, earlier texts under "Replaced wording";
  status `draft` for one Verifier reading.
- 2026-12-07 · Verifier reading of the probe build values: seven findings corrected in place
  (per-endpoint listed prices and figures at the listing of 2026-12-07, control-line check and
  review reservation, 400 message wording, retry window, descriptor field, compaction tokens);
  status `ready`.
- 2026-12-07 · Amendment 3 after the acceptance rerun of amendment 2: the lead's output limit
  16,384 and a 2 MiB generation stream, no condensation on long sources, reviewer refs valid in
  the window with `support_outside_anchors` as a content finding, an actual spill flag,
  `harness_output_capped` and the long repair shape, `parts_invalid` and the host vocabulary;
  AC-19 to AC-23; earlier passages superseded under "Replaced wording of amendment 3"; status
  `draft` for one Verifier reading.
- 2026-12-07 · Verifier reading of amendment 3: five findings corrected in place (generation
  stream limit 4 MiB instead of 2 MiB and AC-19's stub events named, AC-19's reservations
  0.024995 and 0.052367, AC-20's run on the two-window source, AC-23's relay criterion, the
  short-source scope exception for part 5 and the stand A `w2` record); status `ready`.
- 2026-12-07 · Amendment 4 after the acceptance rerun of amendment 3 and product decision 358:
  repairs edit the previous proposal (`PREVIOUS.json` and per-claim status, no two-field shape or
  fragment reset), the conflicting passages and `decided_by` for every refusal, document-level claims
  silenced by a window that finds no support while a contradiction still refuses, one outcome and
  plan rule and the coverage refusal naming `outcomes.plan`, a long source's summary by parts,
  restricted diagnostics on the synthetic layer, and quote location classes with a defined
  normalisation; AC-24 to AC-31; earlier passages superseded under "Replaced wording of amendment
  4"; status `draft` for one Verifier reading.
- 2026-12-07 · Verifier reading of amendment 4: twelve findings corrected in place (`outcomes.plan`
  a fragment claim and `insufficient_evidence` silent for document-level claims only, both within
  decision 358 with owner questions; `PREVIOUS.json` after a relabel and its size; fingerprints of
  unreviewed claims; AC-24's class change, AC-31's kept share and AC-29's missing layer; part 4's
  new sentence; part 6's layer and source text; `door_steps.py` scope; run times 141–184 s and
  USD 0.052; amendment 1's home path replaced by a placeholder); one blocking finding (F6's
  positional overrule of a contradicted document-level claim against decision 358); status stays
  `draft`.
- 2026-12-07 · Architect response to the reading of amendment 4: option (a) of the blocking
  finding (decision 358's own rule): for `summary` and `doc_type` only `later_revision` can be
  outweighed by a later ref, every other contradiction refuses and goes to the repair; `wrong_kind`
  on `doc_type` is read as silent and left to `acceptable_types` and the class tie; part 3's rule 2,
  the final prompt, "Why", AC-26 (c), (d) and (g), AC-31's estimate and measurement and the
  replaced F6 text changed; status stays `draft` for a Verifier reading.
- 2026-12-07 · Verifier confirmation of the Architect response to amendment 4: option (a) resolves
  the blocking finding within decision 358; `wrong_kind` read as silent on `doc_type` holds against
  the class contract and the decision; the reading's reason counts corrected (6 and 6 for
  `doc_type`, 7 and 5 for `summary`); AC-31's revised estimate recomputes; status `ready`.
- 2026-12-07 · Amendment 5 after the acceptance rerun of amendment 4: a reviewer's quote pasted as a
  string resolves (exactly or after amendment 4's normalisation, uniquely), a re-ask is told its
  fault and a third try fits an epoch budget of three, a long text source gets a required fragment
  start at every heading and every block file (the host adds any the agent omits), a long summary
  naming a digit, month or the author's or an actor's name is a content finding sent to the repair,
  the final prompt's "each ref from a window that supports it" is dropped rather than enforced, and
  `CHECKS` asks for polarity and quantity clause by clause; AC-32 to AC-37; earlier passages
  superseded under "Replaced wording of amendment 5"; status `draft` for one Verifier reading.
- 2026-12-07 · Verifier reading of amendment 5: AC-37 folded into the gate run of product
  decision 359 (15 files once each and two more `en47k.md` runs; `d-akt` and `b-otchet` dropped;
  about USD 0.20 expected, a guard at USD 0.50); `summary_names_detail` logged and sent only with a
  repair another finding causes, never refusing an attempt by itself (`sent` added; AC-35, AC-37
  and the owner's open question follow); part 1's quote order, relabel calls, note and third try
  only after protocol faults, and extra reply keys given as a count; AC-32's replay plan and AC-33
  (f); no blocking finding; status `ready`.
- 2026-12-07 · Amendment 6 after the gate of product decision 359 (9 of 15 published) and under
  product decision 360. These changes:
  - refused or malformed optional items are dropped and logged per item, and only blocking items go
    to a repair;
  - a claim budget, a keyword cap and a field limit that names its group;
  - review batches of at most 30 claims;
  - USD 0.10 an attempt and 0.20 a note;
  - an orphan `plan_evidence` is dropped;
  - a refusal cites text, and refusals that rest on one reading are re-checked;
  - each code is explained to a repair;
  - AC-31's count of unexplained changes is dropped.

  It adds AC-38 to AC-45, and AC-45's live run supersedes AC-37's. The passages it supersedes are
  quoted under "Replaced wording of amendment 6". Status `draft` for one Verifier reading.
- 2026-12-07 · Verifier reading of amendment 6: six blocking findings corrected in place:
  - findings map to the proposal's field IDs;
  - anchors are recomputed and the orphan rule rerun after drops;
  - the re-check of a claim whose passages pass 24,000 characters;
  - `doc_type` is not re-checked;
  - marat's five object-form items and 34 claims;
  - batch figures stated without a keyword trim.

  Non-blocking findings also taken:
  - the keyword cap applies only over 120 claims;
  - `HARNESS_NOTE_LOSS` with the losses of earlier attempts;
  - AC-45's pilot cap, budget-stop check, third-try risk, running total and AC-37's items;
  - the old budgets of AC-12, AC-23 and AC-31 under "Replaced wording";
  - the drop table's bare row IDs, `harness_keywords` and mention order;
  - log keys and the `kinds` trigger;
  - the topics sentence;
  - the figures of "What was checked".

  The owner's question on a note that loses every optional item is taken out; such a note is
  published. Status stays `draft`.
- 2026-12-07 · Verifier re-reading of amendment 6: the six blocking findings are resolved in place,
  the batch figures 26 and 22, 27 and 14 hold without a keyword trim; four non-blocking notes
  (a topic row over 30 claims, the prints behind `earlier_dropped`, keeping the row index, this
  log's heading) left to the build; status `ready`.
- 2026-12-07 · Amendment 7 after the gate of amendment 6 (15 of 15 published, `en47k.md` 4 of 4).
  These changes:
  - a re-check overturns a one-window refusal on supported refs inside the claim's anchors after it
    was shown the contradicting lines; only `insufficient_evidence`, `document_class` and
    `unrelated_keyword` drop the position condition, and contradictions are recorded whatever decided
    the claim; a refusal the host holds after a `supported` re-check is logged `held_*`,
    not `confirmed`, and counted in `kept`;
  - a keyword nested one level too deep is unwrapped, a repeated evidence range is bound once, and
    the task shows a keyword's shape;
  - every code that can reach a generation has a line, collected from the source by a test, and
    `harness_proposal_invalid` carries its check;
  - `HARNESS_SOURCE_ACCEPTED` names the reviewed candidate, and acceptance binds a reduced note
    through `HARNESS_DROPS_APPLIED`.

  It adds AC-46 to AC-50 and puts three content rules to the owner. The passages it supersedes are
  quoted under "Replaced wording of amendment 7". Status `draft` for one Verifier reading.
- 2026-12-07 · Amendment 8 after the test stand's browser pass, where the graph skipped both Harness
  HTML notes `reader_not_supported`:
  - every Harness note, of every kind, carries `eligible_runs`, the runs the Harness read, on one line
    after `source_bytes`;
  - the Harness note reader checks and returns them, and still reads a note without them;
  - `enrich_format_version` stays 1, and the graph, search, the host and the web app do not change;
  - notes published without the key are started again; no reader fallback.

  It adds AC-51 to AC-55. The passage it supersedes is quoted under "Replaced wording of amendment
  8". Draft for one Verifier reading.
- 2026-12-08 · Amendment 9, after the root cause of E2's `harness_evidence_range` drops in the a7 live
  check, and under product decision 362. These changes:
  - BOUNDARIES gains `parts`, with byte and character bounds and the heading of each part, and the
    task says that every offset counts UTF-8 bytes and that repeated text is quoted by a longer
    unique passage;
  - a fragment start that is not allowed is dropped and logged, not the attempt;
  - a crossing quote is refused as before, with its range and fragment logged, and the refusal
    lines name the proposal's claim ID;
  - an accepted ref with a byte/character signature is logged, not refused;
  - on the text route the host takes `title` and `date` from the front matter, and the note carries
    `credit_ranges`, which the reader checks; the graph may seed from it (option (a));
  - a long source's task asks for each chapter's organisation.

  It adds AC-56 to AC-62. The passages it supersedes are quoted under "Replaced wording of
  amendment 9". Status `draft` for one Verifier reading.
- 2026-12-08 · Amendment 10, rewritten the same day under the owner's answers of 2026-12-08 (the stand
  takes any text; the Harness reads only Markdown; Docling for every file; only Docling, with no
  earlier reader as its fallback; media on the Harness), and corrected after the Verifier's reading
  and its check of the fixes, both of the same day. This is a first slice:
  - `authorize` admits a text rule with `sources = "all"`, and a listed rule works as before;
  - under the profile the Harness describes the stored base's body of every kind, media included
    on a synthetic instance, on the text route. Eligible ranges come from the Docling receipt, the
    text converter or the whisper base, and a picture's `read_pages` reading is eligible;
  - media needs transcript consent. A refused media item ends `skipped / speech_text_not_authorized`,
    and its note leaves out the speech header keys;
  - an earlier reader's base, and a base whose receipt is not ready for a reason other than chunk
    projection, ends `skipped / section_map_unavailable`;
  - the publication map stays for html and pdf;
  - `HARNESS_HANDOFF_VERIFIED` names `kind`, `reader` and `egress`;
  - no fallback to the earlier Enrich. Under the profile, no fallback to the earlier readers either:
    a file Docling refuses ends `failed` with `docling_<class>`. The server and the web app learn
    the four reasons;
  - the PDF pixel account reserves two pages at a time instead of every page, after a measurement,
    and `ObjStm` is no longer held;
  - under the profile, the named fidelity holds become unchecked and logged. Pictures that are not
    PNG or JPEG, or past the sixteenth, are left unread instead of holding the file;
  - the note format and its readers do not change;
  - next slices: TXT and Markdown through Docling, media through Docling with a time map, sources
    over 64 KiB, picture files, cleanup.

  It adds AC-63 to AC-72. The passages it supersedes are quoted under "Replaced wording of
  amendment 10". Status `draft` for one Verifier reading.
- 2026-12-08 · Verifier reading of amendment 10. Part 9's figures and the relay forms hold. These six
  findings are blocking:
  - the fixture's reasons against the server's vocabulary test;
  - the 16 MiB source check, which a media file passes;
  - two describe results the host refuses;
  - the reach of `Unowned`;
  - part 9's gate, which cannot be measured as written;
  - part 10 outside the profile.

  Twelve findings are non-blocking. Status stays `draft`.
- 2026-12-08 · Verifier check of the amendment 10 fixes. The six blocking findings of the first reading
  are resolved. Two new findings are blocking:
  - part 3's claim that a stored Docling base always has a ready receipt; every default-route
    converter keeps the base when chunk projection fails;
  - part 9's gate, whose scan-asset condition cannot hold before step 2's scan render.

  Twelve findings are non-blocking. Status stays `draft`.
- 2026-12-08 · Architect response to the check of the amendment 10 fixes. Part 3 accepts a receipt
  that failed only in chunk projection, and part 9 measures with step 2 applied and a 1,200 s bound.
  N1 to N12 were taken or answered.
- 2026-12-08 · Verifier closing check of amendment 10: both blocking findings are resolved, and
  N1 to N12 are handled. Using `model_config._rule_could_match` read-only is acceptable. No new
  defect was found. Status `ready`.
- 2026-12-08 · Part 9 amended after its measurement: the measure-first gate failed (one-pass
  Docling keeps every page's images while picture crops are on). A PDF is now converted in windows
  of `W` pages with Docling's `page_range`, in one worker process and attempt. The windows are
  joined into one reply with continuous IDs, and the preflight chooses `W` (3 for A4) and reserves
  for a window. A new gate, and new AC-72 and AC-70 clauses, check it. Status `draft` for one
  reading of this part.
- 2026-12-08 · Verifier reading of the amended part 9: `page_range`, the pipeline cache, the release, the account for `W` and the gate are confirmed against Docling 2.99.0 and the worker. Four non-blocking notes: the full renumbering list, `page_range` as a tuple, the guard's window state, and cross-page paragraph merges in "Across windows". Status `ready`.
- 2026-12-08 · Part 9 gate corrected after the windowed measurement. The growth bound between two
  high-water marks is replaced by a trend bound on the resident size after each window's `gc`,
  read with `psutil` from the pinned worker interpreter, and an absolute peak of 4096 MiB for 128
  pages. The `hybrid_chunker` cache made during the build is recorded as part of part 9. Status
  `draft` for one reading of this correction.
- 2026-12-08 · Verifier reading of the corrected part 9 gate: psutil's chain, the hook's place after `gc.collect()`, the `hybrid_chunker` cache and the 4096 MiB bound are confirmed. One blocking defect: the single-sample end comparison and the least-squares slope turn on the reported 2.2–3.4 GiB swings. The fix is medians of windows 5–14 and 34–43 within 128 MiB, and a Theil–Sen slope ≤ 4 MiB a window. Status stays `draft`.
- 2026-12-08 · Part 9 gate corrected after its reading: the trend is a median comparison and a
  Theil–Sen slope, the evidence records the interquartile range, and the hook's signature and its
  lookup at each call are stated. Status `draft`.
- 2026-12-08 · Verifier closing check of the corrected part 9 gate: the median and Theil–Sen trend, the interquartile range in the evidence, and the `WINDOW_END(index, first, last)` hook, looked up at each call, are confirmed. Status `ready`.
- 2026-12-08 · Part 9 gate, final form (the orchestrator's decision): the pass conditions are an
  absolute peak of 4096 MiB on 128 pages, with `pdf_page_limit` bounding every admitted PDF, and live
  pages ≤ `W` with slack 0. The steady trend is recorded in the evidence only. Status `draft` for
  one confirming reading.
- 2026-12-08 · Verifier reading of the final part 9 gate: the figures, the hard conditions against part 9 and AC-72, and the live-page catch of a leaked page image are confirmed. One blocking defect: "bound memory for every PDF the route admits" holds for page images but not for native memory, which is measured on A4 text only. The fix scopes the guarantee. Status stays `draft`.
- 2026-12-08 · Part 9 gate, final form, corrected after its reading: the bound is stated as
  measured on A4 text pages, with the raster account bounding page images for every admitted PDF;
  the series ranges are exact, and the live-object count is marked as the builder's report. Status
  `draft`.
- 2026-12-08 · Verifier closing check of the final part 9 gate: the scoped guarantee, the exact series ranges and the builder's-report marking are confirmed. One non-blocking note: the 1906 MiB floor holds for windows 5 to 43 only. Status `ready`.
- 2026-12-08 · Amendment 10 corrected after its live check. Whitespace-only gaps between Docling
  items are eligible, which restores item starts and long-source windows; a media row's ending
  `\n` is eligible. A quote across a masked span is diagnosed `crosses_masked` with a true repair
  text. When a page job's reading exists, Docling's OCR of the same picture or page is not
  eligible. A Docling base is told by its `comparison_receipt_sha256`, which fixes the CSV base.
  AC-67 and AC-70 gain cases. Status `draft` for one reading.
- 2026-12-08 · Verifier reading of the live-check correction: points 1, 2 and 4 and the scanned-page part of point 3 are confirmed against the test stand's code and receipts. Two blocking defects: the PDF picture rule would mask a picture's own reading and does not name `office.slots[].outcome`; the image rule must require `mode: "scan"`. Status stays `draft`.
- 2026-12-08 · Answer to the reading of the live-check correction: point 3's PDF rule now finds a reading by `office.slots[].outcome: "read"`, masks text items by the picture's `id` and never the picture item; the image rule requires `mode: "scan"`; the whitespace rule is applied once, in `source_spans`; the repair excerpt stays out of `quote_facts`' dict and the log. AC-67 gains two cases. Status stays `draft`.
- 2026-12-08 · Verifier closing check of the live-check correction: the point-3 rules, `mode: "scan"`, the whitespace rule in `source_spans`, the excerpt kept out of `quote_facts` and the two new AC-67 cases are confirmed. Status `ready`.
- 2026-12-08 · Amendment 10, second live correction: F1, the worker's process total is the pilot's deliberate ceiling, not the note cap; it now exists only when the instance sets `MEMORY_OS_DSH_PILOT_CAP_USD`, `MAX_PILOT_SPEND` is removed, and the note cap stays amendment 6's USD 0.20. F2, N gains an `entities` step that reads the transcript's punctuation references as their characters, mapped back through N's byte spans (option b); runs of spaces lie only in masked prefixes. AC-67 and AC-70 gain cases; AC-70's cap wording is corrected. Status `draft` for one reading.
- 2026-12-08 · Verifier reading of the second live correction: F1's removal of `MAX_PILOT_SPEND` (no test or launch entry relies on 0.95) and F2's `entities` step (whole-reference spans, `crosses_masked`, exact matches first, `{0,5}` in the fixture and the server) are confirmed. One blocking defect: AC-70's rerun keeps the local stand's 0.20 ceiling and would refuse the media notes again; the fix names the launch entry's change. The section stays `draft`.
- 2026-12-08 · Answer to the reading of the second live correction: AC-70 now has the stand's launch entry set `MEMORY_OS_DSH_PILOT_CAP_USD` to the run guard's room, or leave it unset, before the rerun, recorded in the evidence; AC-45 reads "within the run guard's USD 0.95"; matching a reference inside a code span is accepted in F2.
- 2026-12-08 · Verifier closing check of the second live correction: the AC-70 fix, the AC-45 wording and the accepted code-span match are confirmed. Ready to build.
- 2026-12-08 · Amendment 10, the window account corrected: a render counts at its output size, and a crop at its size at that scale; the renders of one page and scale are covered until together they reach one whole-page output, and only the excess is charged. A guard refusal that Docling catches ends the attempt with the guard's own code. The worker's codes use hyphens; `read_worker` reads `[A-Za-z][A-Za-z0-9_-]{0,63}`, or else names `comparison_worker_signal_<n>` / `comparison_worker_exit_<n>`. The owner's PDF peaked at 2,932 MiB against part 9's estimate of about 2.5 GiB. AC-67 cites the debugger's 9 tests; AC-70 gains cases. Status `draft` for one reading.
- 2026-12-08 · Verifier reading of the window account correction: the bound (coverage up to one whole output per page and scale, the rest charged), the kept refusal raised after each `convert`, and the reason forms against `reason_code` are confirmed. Three non-blocking notes: the test count and "still to add", the order of the runtime check, and the skipped sandbox cases. Ready.
- 2026-12-08 · Answer to the reading of the window account correction: AC-67 counts 11 tests, including the account tests at lines 181 and 196 (line 181 covers the refusal past the balance), and "still to add" is dropped. Only the sandbox check comes before the code line; the missing-module check applies when no code line exists. The evidence records that the seven code-reading cases ran.
- 2026-12-08 · Amendment 11, the Harness on the deployed instance (product decisions 368, 352 and 353): the profile names the instance's layer (`synthetic` or `owner`, equal to the models file's), the `customer` layer stays refused, and nothing is sent without a rule for the item's material; media goes to the Harness under `owner` through `harness_media_allowed(eff, profile)`; a once-a-process check that the pinned image runs on a local Docker, and a test that freezes the verified container flags; under `owner` the process ceiling must be set and is kept per UTC day (USD 2.00 proposed); `layer` on `HARNESS_HANDOFF_VERIFIED` and a new `HARNESS_SANDBOX_CHECKED`; notes made before the switch are not re-run; the instance's switch (launch entry, models file, web build, backup) described for the orchestrator; built in the main copy on SPEC-092. AC-73 to AC-80. The section is `draft` for one Verifier reading; the front matter stays `ready`.
- 2026-12-08 · Verifier reading of amendment 11, against the code: the profile and layer rule, the owner-layer egress through the file's own rules and the broker's `only` allowlist, the container facts, diagnostics off, the code-form keys, no re-run before the switch, and the one-way migration from schema 7 to 8 are confirmed. There is no `[a, b]` part, so nothing duplicates SPEC-093 part 7. Four blocking defects: media refusals all end `speech_text_not_authorized`; the verified Docker endpoint must be pinned for every child process; two AC-74 cases are configuration refusals; AC-79 needs a fixed baseline. The section stays `draft`.
- 2026-12-08 · Amendment 11 corrected after its reading, against the code. The four blocking fixes:
  - every `authorize` refusal of a media item ends `skipped / speech_text_not_authorized`, and `preflight` is called outside that inner `try`, so `pilot_cap_unset` and `sandbox_unverified` hold for media (part 2, part 4, part 9, the scope);
  - the check keeps the verified endpoint `E`, and every `docker` child runs with `DOCKER_HOST=E` and no `DOCKER_CONTEXT`; `generate` and `review` refuse without a verified endpoint (AC-76 cases);
  - AC-74's two no-rule cases are checked through `config check --json` (`job_without_egress`);
  - AC-79 diffs against copies and SHA-256 values taken when the build starts.

  The six non-blocking points are taken: `_reserve` reads the profile and refuses an unset ceiling under `owner`; `SANDBOX_LOCK`; `docker_unavailable`; part 8 step 4 stops and restores on a failed check and expects the OpenRouter endpoint without `forwards_to` (and `recorded` within 200 characters); the way back removes the invented files first; line numbers are the main copy's. One defect found in the check: the media test "layer equals profile" would break SPEC-092's route matrix test, so `harness_media_allowed(eff, profile=None)` adds the owner case and keeps the synthetic answer; `_harness_media` is not changed. Status `draft` for the Verifier's check of the fixes.
- 2026-12-08 · Verifier closing check of amendment 11: the four blocking fixes, the six points and the extra `harness_media_allowed(eff, profile=None)` fix are confirmed against the code (SPEC-092's matrix test holds; SPEC-091's `answer` lines are untouched). The section is `ready`; building it still needs the owner's word.
- 2026-12-08 · Amendment 12 (product decision 368, "Harness diagnostics kept in the deployed instance for 7 days"): the opt-in `MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS` (1 to 7, only under the profile `owner` on an `owner` file, refused `owner_days_profile` or `owner_days_invalid`); the Harness session exported from the worker as `harness-session.tar.gz` beside today's diagnostics; the 7-day prune with a 1 GiB cap and an hourly sweep; `HARNESS_DIAGNOSTICS_MODE`, `HARNESS_DIAGNOSTICS_PRUNED`, `transcript_bytes` and `check`; the launch change of the deployed instance's entry; AC-81 to AC-87. Section status `draft` for one Verifier reading.
- 2026-12-08 · Amendment 12 revised after its Verifier reading: the session export from the container (`session.py`, the `WORKER` change, base64 parts) is dropped. The transcript is written on the host, one `harness-call-<K>.jsonl` per Harness call through `keeper.harness_call`, from the worker's `dsh --json` rows, the observer's new armed `carrier_transcript` rows (every session, strings up to 64 KiB) and the broker's rows. It is tied to the call, so the passes of product decision 370 are covered. New per-call line `HARNESS_TRANSCRIPT_KEPT`; `HARNESS_DIAGNOSTICS_KEPT` unchanged; the sweep runs on every instance, stops on `stopping` and carries `operation=`; findings 4 to 12 taken. AC-81 to AC-87 rewritten. Still `draft`.
- 2026-12-15 · Amendment 13: a PDF page over the raster limit is read at a reduced size from a reading copy
  (SPEC-117, T-154); `pdf_raster_limit` holds only when the copy cannot be built or does not fit.
