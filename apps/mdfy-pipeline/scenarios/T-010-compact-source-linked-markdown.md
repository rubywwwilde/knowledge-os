# Verify compact source-linked Markdown

Run from the module directory in its locked Python environment. Use a new
workspace outside the repository for each command. The live checks start
Knowledge OS with `pnpm start`, register a watched folder and read the result
through the normal host, authenticated Door API, event feed and read-only SQLite.
Set `MEMORY_OS_TEXT_MODEL=gpt-6.1-terra` and
`MEMORY_OS_TEXT_ENDPOINT=https://api.openai.com/v1`. Make the provider key
available through the project-approved local launcher and disable the page role.

```sh
.venv/bin/python -B scenarios/check_semantic_text.py NEW_LIVE_WORKSPACE --capture-replies
.venv/bin/python -B scenarios/check_semantic_text.py NEW_GROUPED_WORKSPACE --only return.md --qa-group-records 4
.venv/bin/python -B scenarios/check_semantic_text.py NEW_LITERAL_WORKSPACE --mode controlled
.venv/bin/python -B scenarios/check_semantic_text.py NEW_TURN_WORKSPACE --mode turns
.venv/bin/python -B scenarios/check_semantic_text.py NEW_OFFLINE_WORKSPACE --mode offline
.venv/bin/python -B scenarios/check_semantic_text.py NEW_FALLBACK_WORKSPACE --mode fallback
.venv/bin/python -B scenarios/check_semantic_text.py NEW_OVERSIZE_WORKSPACE --mode oversize
.venv/bin/python -B scenarios/check_semantic_text.py NEW_HISTORY_WORKSPACE --mode historical --history-data V1_TEXT_DB V1_PDF_DB FAILED_TEXT_DB V2_TEXT_DB
```

The historical arguments are preexisting fictional databases with readable
original synthetic files. The runner opens each original read-only and operates
on its SQLite backup. `--reuse-discovery` and `--reuse-intermediate` accept
previous audit workspaces containing captured fictional replies. Replays require
a match of the full provider request hash. Final synthesis and native-source
review always dispatch to the configured provider. The transport observer
independently checks the recipient, model, contiguous eligible source,
synthetic metadata exclusions, contribution ranges and local concept
provenance. Native review rows are checked in order against their own physical
fragments, including exact reuse of a row where review windows overlap. The
observer counts whole-paragraph selectors and validates their source row and
length. It records request counts and hashes.

## Offline recovery, rendering and atomic publication

The independent reader reads opening YAML, decodes visible fields, renders the
Markdown to check active unique anchors, recovers every byte of each source
chunk, validates the index and reconstructs graph nodes and typed edges.

```python
from pathlib import Path
from compact_note_reader import read_note

note = read_note(Path("result.md").read_bytes())
assert b"".join(fragment["source"] for fragment in note["fragments"]) == note["source"]
for row in note["guide"]:
    print(row["kind"], row["fields"], row["links"], row["evidence"])
```

Use the `scenarios/` import path. The offline mode runs with socket creation
and SQLite connection disabled. It rejected ten independent malformed
notes covering the source digest, evidence selection, qualifier bindings,
span IDs, anchors, active markup and duplicate row IDs. Changing a typed clock
into a speaker passed structural checks and failed the independent source
comparison. A separate case recovered a field with 1,400 ordered references
across continuation lines. A synthetic action's actor and due each resolve to
their own typed graph edge. Claim subject, relation, object, attribution, local
concept and literal mention recover via stable note-qualified identifiers.

The real host controlled note covered a multibyte person name, local-only front
matter, a fenced marker lookalike, active-markup strings supplied by the mock
provider, an authored final line without a newline and an ambiguous unlabelled
interjection. The link and HTML-like strings were displayed as literal guide
values. The base and the completed publication each have one write in the feed.
The first fragment's claim and concept share a single registered assertion
span. An unlabelled new paragraph has no invented speaker cue. A separate
controlled long paragraph produced three physical chunks. Both chunks of the
long turn link to one speaker span, the next speaker has a distinct span, and
the original unterminated EOF survives.

## Live fictional guide results

Results below were observed on 2026-11-21. The six shorter watched TXT and
Markdown inputs used six exact discovery replays, six live final synthesis
requests and six live native-source review requests. The prior short run used
five live discovery calls on the same fixture bytes. The long input used 12
exact discovery replays, five exact intermediate replays, one live final
editorial request and seven live native-source review requests. The provider
returned 18 valid whole-paragraph selectors across the seven inputs. Every final
source-review stream reached the last eligible native byte. The long run
processed 168,861 eligible bytes.

| Fixture | Fragments | Contents rows | Outcomes | Unique spans | Local concepts |
| --- | ---: | ---: | ---: | ---: | ---: |
| Interview in Russian | 2 | 2 | 0 | 19 | 4 |
| Disagreement and negotiation | 3 | 3 | 4 | 28 | 6 |
| Lecture and Q&A | 2 | 1 | 0 | 17 | 3 |
| Planning | 1 | 2 | 5 | 18 | 3 |
| Dated goal and competing options | 1 | 2 | 7 | 31 | 4 |
| Sparse observations | 2 | 2 | 0 | 4 | 2 |
| Long workshop notes with a late return | 19 | 7 | 0 | 52 | 30 |

The interview connects ventilation and watering only under condensation and
retains the distinct late control-bed finding. The disagreement distinguishes
a scoped paper-card accord, an unaccepted scanning proposal and consent
condition, the deferred sensor suggestion, and adoption of the ledger trial
without approving process replacement. The lecture preserves both inlet lag
and its reversed direction on a falling tide, with printed title, date and
byline. Its fence, authored link and table survive exactly.

The planning note locates Suri's calibration and its date in separate supported
fields, Ada's undated test, the hatch inspection with unknown assignee and date,
and unresolved wrench clearance. It retains the salinity limitation and
distinguishes the dry-week target from a capacity promise. The Contents phrasing
compresses Suri's offer and Ada's acceptance into Suri accepting the work. It
retains the owner, accepted status and date, and omits who confirmed the offer.
The filter discussion
preserves the two separately attributed preferences, a later conditional
revision, the absence of a selection, a dated desired cistern state, an undated
commitment, and separate actor and due evidence for dispatch to the lab. The
sparse report omits outcomes and its local concepts have substantive evidence.
One long-note Contents row links the heating discussion to the late electrical
precaution. The ceramic float's final distinct topic is present with the correct
caveat. The precaution is not classified as an assigned action.

The final run used paragraph-level source review and preceded export.
The longest published summary, statement or description was 289 characters.
Every returned note started its guide by line 20 and matched the SHA-256 of
the exact exported bytes. The independently normalized source and source hash
also matched. The long result was 179,739 bytes and 1,255 physical lines. These
are synthetic results. The pinned transcript has a separate evidence record.

### Targeted agreement verification

Only the two cases that published an agreement were rerun with the final
agreement challenge. Each real watcher attempt used one exact discovery
replay, one live synthesis and two live source-review requests. The second
review in each attempt recorded `agreement_check=1` and was validated. The
table gives the latest counts for both cases. The remaining five exports
retain the results from the paragraph-level run.

The disagreement note keeps the agreement to use paper cards separate from
the unresolved scanning and sensor proposals. The ledger agreement applies
to a trial and leaves checkout replacement undecided. The dated-goal note
grounds the sample dispatch in Toma's commitment and Nika's confirmation
of his responsibility by 2 April 2044. It leaves both filter options open
and retains the independent silt-free target and undated jar-marking action.
Both retested exports match their verified host, HTTP, event and SQLite
publications by SHA-256.

## Historical reads and exact fallback

The runner reopens one each of v1 text, v2 text, v1 PDF, and failed text. Their
host and HTTP representations agree with byte-identical SQLite notes and
unchanged existing feed rows. Explicit v1 text reprocessing with 17 controlled
requests advances its epoch, keeps its item ID, appends one restart and two
note writes, and produces v3 with the original normalized source. No old note
changes merely from starting the host or reading it.

With the text role unset, the current state reports `model_not_configured`.
A malformed response yields `section_map_invalid`. Both publish the same exact
base note, with only one write. An indivisible encoded claim larger than
2,048 bytes yields `section_map_limit` and one base-note write. For each failure
the logs show conversion committed, then description's terminal reason and
the host's verification of the stored base. In the successful controlled
route the digest and epoch correlate the conversion and describe units with
both feed writes, `TEXT_GUIDE_VERIFIED`, and the verified host result.

A controlled source-review replay returns a 600-character chapter description
ending mid-word, then returns a complete 60-character description for the same
native evidence. The first edit is rejected as `section_map_invalid` before
publication. The retry prompt requests short, complete sentences. The
complete description is published with only the base and final note writes.

A separate controlled native review supplies five paragraph IDs inside one
physical fragment, with two identical short assents at different offsets. The
provider selects the second assent by ID and separately selects the paragraph
that limits its scope. Recovered UTF-8 coordinates confirm the second assent
and its speaker label, the separately grounded scope and exact actor and due
spans for an independent action. The selector itself does not appear in the
published Markdown. The host, HTTP response, feed and SQLite agree on the
final note. This run publishes ten native spans and two note writes.
