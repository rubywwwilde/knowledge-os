# File-to-Markdown pipeline

Planning baseline agreed in Q-001, including the source boundary in DEC-002. The target is a Python service under `apps/mdfy-pipeline/`. The [map](MAP.md) records the implemented PDF reader, standalone HTTP service and watched-version integration in Knowledge OS. The Memory OS source already contains the readers, steps, runner and event store. Its HTTP service and same-port MCP interface are specified. The interfaces below describe the target.

## Host boundary and caller contract

Knowledge OS and the pipeline ship together and share a local filesystem. Knowledge OS owns each original and its versions. A submission identifies one file by its absolute local path. The service opens it read-only in place. Neither transport uploads the file, and the pipeline never copies, renames, moves, modifies or saves the original again. The service identifies the bytes by SHA-256 and returns the complete Markdown note, including its YAML header, once available. Identical bytes identify one item. An unsupported format or failed conversion produces a card with a reason. Knowledge OS owns grouping, Lake records, graph and search. It can consume the answer without opening a pipeline database or vault.

The [TXT and Markdown route](../specs/SPEC-007-watched-text-and-markdown.md) adds an optional text-format hint paired with the expected source digest for extensionless host blobs. The watched placement supplies the hint. The ordinary path-only request remains valid, and both forms read the source in place. The host passes both fields for watched text candidates.

The bundled service implements five JSON HTTP operations under `memory-os-door/2`. A reference is the item ID or SHA-256. The target adds MCP at `/mcp` on the same port and a dedicated item-log operation. For an item’s durable events today, use `GET /v1/changes?item={ref}`.

| Operation | HTTP (implemented unless marked planned) | MCP (planned) |
|---|---|---|
| Submit one path | `POST /v1/notes` | `note_submit(path, wait_seconds=0)` |
| Read note, stages and finality | `GET /v1/notes/{ref}` | `note_get(ref, wait_seconds=0)` |
| Reprocess the referenced host file | `POST /v1/notes/{ref}/again` | `note_again(ref, wait_seconds=0)` |
| Follow durable changes | `GET /v1/changes` | `note_changes(after_event=0, limit=200, item=null)` |
| Read one item's process log | Planned: `GET /v1/notes/{ref}/log` | `note_log(ref, after=null, limit=200)` |
| Discover stages, worker state and model roles | `GET /v1/status` | `door_status()` |

### Compact native text note

The [compact note contract](../specs/SPEC-009-compact-source-linked-markdown.md) brings the brief and thematic Contents to the start of the exported file. Readers can follow a topic to disjoint passages. Code can recover each source quotation from a version-bound range in the original body. An action, its actor and its due phrase can refer to different passages. The machine representation shares evidence identifiers across consumers so a reader, chunker and graph extractor can work from the same file offline. Production emits v3 for newly enriched native text. Before publication the model reviews the candidate guide and local concepts against successive batches of eligible source passages. Each paragraph has a local identifier during review. The model can select a short original turn by that identifier, including its speaker, or cite a precise excerpt. Code resolves each selection to exact UTF-8 ranges. Invalid references and clipped descriptions trigger a bounded retry before publication. A final check revisits the native turns supporting an alleged joint agreement and the neighboring responses, retaining the difference between what the participants supported and the means they left open.

### Planned speech route

The [watched speech specification](../specs/SPEC-010-watched-speech-to-timed-markdown.md) defines ownership of stream inspection, local decoding and recognition, transcript assembly and compact publication. Its [architecture decision](../decisions/DEC-008-speech-timeline-and-module-boundaries.md) records how those parts connect to the file version and recording clock. The current implementation is described in [MAP.md](MAP.md).

### Historical v2 native notes

Version 2 of the native text note separates the source ranges used for chunking from the topic ranges shown to a reader. A topic can continue across discovery windows. Its links resolve to ordered fragments in the same document version. The header draws on topics and source-backed statements across the document, retaining who said what and with what degree of certainty when the text establishes it. Knowledge OS can consume both levels from the returned Markdown. [Slice contract and acceptance](../specs/SPEC-008-fragments-topics-and-synthesis.md)

### Follow one file

```text
Host submits one absolute path
  → server streams the file read-only to compute its SHA-256
  → request waits in RAM with its SHA-256
  → worker reads the file in place and checks the bytes against the submitted SHA-256
  → worker records the outcome and produces the Markdown result for that version
  → worker selects remaining units, including eligible model work
  → host reads the note, stages and final flag by item ID or SHA-256
```

With a zero wait the host can move on immediately after submission and poll by hash. To show a batch, the host keeps the submitted hashes and looks up each file. It can display “pending” for its own bookkeeping. The contract reports a queued submission through `submission.outcome`. A request waiting in RAM has no durable event. Status gives the count of queued submissions and reprocessing requests, plus the worker list. After receipt the host can follow an individual item's events using the change feed.

Submit, read and reprocess accept a wait of 0–120 seconds. Poll while `final` is false. The bundled service marks an item final when it has no queued submit or restart and no durable work due. Inspect `stages.convert`, `stages.describe`, their reasons and the note. With no text role, a converted text note is final with description skipped as `model_not_configured`. A PDF can retain the earlier `waiting/not_described` projection. A failed description leaves the base note available. The current service returns an empty `blocked` list. A disconnected caller ends its wait while the worker continues.

## Execution and extension

The bundled service has one worker. Between units it takes the oldest queued submission or restart first. When that queue is empty, it selects the oldest receipt with work due and runs its next stage, `convert` or `describe`. PDF conversion selects native, mixed, scanned, blank and unread routes per page. A configured text role discovers sections and builds the header within the description unit. Page recognition runs inside conversion. The service reports the flag role as unavailable.

The donor design provides a declarative runner for future steps. A video route could use audio segments and changed frames as work units. The service can expose those units when implemented.

- **Add a format.** Register its conversion function, eligible-text reader and any identifying signature together in `routes.py`. The Door recognizes PDF by signature and selects text for a verified text candidate. Each route owns its verified source reads, limits and processing units. Extend the watched-file filter and client schema when enabling a kind in Knowledge OS, then test it from a watched version. A future video reader can stream audio segments and select changed frames without inheriting the PDF byte-buffer limit.
- **Add a processing step.** The current worker dispatches `door_steps.convert` and `door_steps.describe` explicitly. A new public stage needs scheduling, persistence, status and host-client support. The target layout below shows where reusable step declarations would live if introduced.
- **Observe and recover.** The database records `step_started` and `step_finished` with the route and result. Resume the change feed from its last event number. Pair step events by `unit`, so the caller can follow interleaved work if the worker list grows. A request still in the in-memory queue can disappear on restart. For a lost submission, look up the hash. On 404 the host can submit the path again and compare the returned hash with the original submission. For reprocessing, compare the final item's `epoch` with `again.from`. A higher epoch confirms a recorded restart. The stage outcome shows whether the source could be read and processed. An unchanged epoch after a server restart calls for repeating the request.

### Section map and book header

The PDF route uses the validated section map as the input to book-level enrichment. Each section ID connects one pair of body markers with one contents entry carrying a title, a description and grounded keywords collected during the same model pass. A downstream consumer can carry that ID into a smaller chunk and resolve a concept to its passage. The module returns the map with the note. Knowledge OS owns indexing and graph construction.

The caller should be able to recover the full base body from the annotated result and distinguish a completed whole-book description from a failed or unconfigured attempt. The [whole-book specification](../specs/SPEC-005-whole-book-section-map.md) specifies the wire representation, eligible model input, aggregation and acceptance. The [implementation map](MAP.md) lists the source, model and publication components.

### Document evidence

The existing discovery call proposes document credits and statements in each section. Each claim has a subject, relation, object and attribution in the source language. Code resolves its quote to a page and a half-open UTF-8 interval in the unmarked body. The page-reading call can propose claims from a scan or diagram. Those offsets resolve to its local transcription or description. They carry the distinct source `page_model`. The book-level synthesis still receives only the compact section catalog. The [evidence specification](../specs/SPEC-006-grounded-document-evidence.md) defines the publication and acceptance contract.

## Target file layout

Keep the existing Python import path, `src/memory_os/`. The table describes the target decomposition. The current worker and durable store live in `door.py`, `door_steps.py` and `door_store.py`. The [module map](MAP.md) lists the files used in the running service.

| Location | Responsibility |
|---|---|
| `converters/`, `steps/` | Readers are grouped by format and steps by processing stage. For example, an EPUB reader would extract Markdown inside the existing conversion step. A step that generates a summary for converted notes would declare its own work and join the composition. |
| `runner.py`, `composition.py` | The runner selects and executes work. The composition declares step order and model roles. |
| `db.py`, `store.py`, `notes.py` | Database events and queries, read-only access to host files with digest verification, and Markdown note rendering, respectively. |
| `door.py`, `door_http.py` | The first implements the server operations and worker lifecycle. The second listens on loopback and connects HTTP and MCP requests to those operations. |
| Outside the package | Put tests and runnable scenarios at module level. Keep scripts for standalone tasks and reusable processing logic in the package. |

**File size limit.** Each hand-maintained product code file, including tests, scenarios and scripts, may contain at most 1,000 physical lines, counting blank lines and comments. Vendored methodology tooling such as `methodology/gm.py` is outside this limit. When a file needs splitting, extract a responsibility a reader can name, such as schema migrations from `db.py`. Keep unrelated helpers with their callers instead of collecting them in a generic utilities module.

## Operating and storage boundaries

One server serves an instance, bound to IPv4 loopback. The HTTP listener checks the Host, checks the Origin when supplied, and requires a bearer token on its JSON routes. The planned MCP endpoint shares these access rules. The server refuses directories, symlinks and paths inside its instance. The server bounds open calls and queued requests. Models and endpoints are named at startup by role. With no model configured, processing stays local. Discovery receives eligible visible native text, including the native portion of mixed pages. Image descriptions and scan transcriptions stay local to the converted note. Book-level synthesis receives the ordered section catalog or its validated group descriptions. Development fixtures use synthetic material. A real-material probe uses a separately authorized source, recipient, model and page selection in a private instance.

**Agreed storage boundary.** The donor copies source bytes into a content-addressed store and writes notes into its own vault. The bundled pipeline reads host-owned files and versions directly, without an archive of input files. It may keep the processing metadata it needs, including path, digest, stage outcomes and durable events. The API returns the Markdown result. The standalone service keeps the current Markdown with item state and events in its instance SQLite database so it can answer after a restart. Long-term retention by Knowledge OS remains open.

On every read for conversion or reprocessing, verify that the version actually consumed still matches the item's digest, including changes during the read. If the path disappears, becomes unreadable or yields different bytes, report the reason for that attempt. Only publish a successful result for bytes verified against the requested version. An earlier note cannot stand in for a failed attempt, and changed bytes require a submission under their own digest.

Design sources are the donor engine's specifications of a caller giving a file path and getting the enriched note over HTTP and MCP, and of the pipeline as a module built from steps; its architecture map; its decision that the door is built before the watched folder; and its historical storage question. The module's own records restate what it relies on.
