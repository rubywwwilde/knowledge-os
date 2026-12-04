"""Live acceptance observer. Verify provider input in memory and persist identifiers, digests and counts only.

Acceptance tooling outside the product: the service never imports it. A `sitecustomize.py` in a folder
outside the repository calls `install()` when `SPEECH_ACCEPTANCE_AUDIT` is set (SPEC-062, "The request
observer"). The report is rewritten after every dispatch and holds exactly one description.

Report keys (besides the per-shape counts of SPEC-011 AC-7: `discovery`, `discovery_bytes`,
`other_calls`, `refused`, `requests`; the document-type request of SPEC-071 is counted under
`requests["type"]` only, its rows `{"id","text"}` checked against the transcript like every other row):
- `dispatches`: one record per model request, in order. A request is one `SECTION_MODEL_REQUEST` event, a
  retry included. Each has `seq`, `shape`, `characters`, `system_sha256`, `schema_sha256`, `agreement`,
  `second_attempt` (review only) and `prefix_sha256` (the dispatched prompt without its retry span, suffix kept); a review one also `quote_form`, the yes/no facts, `rows` (row ID and
  fragment ID of each source row), `draft` (each draft row ID with its fragment IDs), `local_fragments`
  and, from the answer the transport returned, `edits` (group, edit, target ID, cited row IDs), `concepts`
  (cited row IDs of each local concept), `catalog` (0 or 1) or `answer_unreadable` (1).
- `row_ranges`: each review row ID's `[start_byte, end_byte)` in the transcript, the rows laid end to end in
  ordinal order; `fragment_ranges`: each fragment's `[first_byte, last_byte]` (both inclusive);
  `tiled`: 1 only when the rows laid end to end equal the transcript byte for byte.
No prompt, transcript or answer text, concept label or key is ever stored.
"""
from contextlib import closing
import hashlib
from html import unescape
import re
import json
import os
from pathlib import Path
import sqlite3
import subprocess

from memory_os.notes import split_note
from memory_os.speech.guide import _SPEECH_BASE


KINDS = ("agreement", "proposal", "goal", "action", "open_question")
ENDPOINT = "https://api.openai.com/v1"
MODEL_VARIABLES = ("MEMORY_OS_ALLOWED_MODEL", "MEMORY_OS_SPEECH_TEXT_MODEL", "MEMORY_OS_TEXT_MODEL")
AGREEMENT_MARK = "This is the final challenge to alleged agreements."
RETRY_MARK = "\nA proposed edit failed validation."
GROUPS = ("chapters", "overview", "outcomes")
# The review's identifier forms: a value of a model answer is stored only in one of them, else as `?`.
_ROW = re.compile(r"r[1-9][0-9]*")
_FRAGMENT = re.compile(r"f[0-9]+")
_DRAFT = re.compile(r"[cso][1-9][0-9]*|new")
_EDITS = ("add", "replace", "extend", "remove")


def caps(transcript_bytes):
    return min(12, 2 + transcript_bytes // 1000), min(24, 2 + transcript_bytes // 500)


def classify(schema):
    """Request type from the response schema's shape: discovery or other, intermediate, final,
    editorial, review or type (the document-type request: properties `meeting_record` and `doc_type`)."""
    props = schema.get("properties", {})
    if {"meeting_record", "doc_type"} <= props.keys():
        return "type"
    if {"overview", "outcomes", "concepts", "catalog"} <= props.keys():
        return "review"
    if "synthesis" in props and "chapters" in props:
        items = props["chapters"].get("items", {}).get("properties", {})
        if "candidates" in items:
            return "editorial"
        return "final" if "tags" in props else "intermediate"
    return "other"


def _has_kind(node):
    """True if an overview row schema (directly, or as the row of a review change) carries a kind."""
    if not isinstance(node, dict):
        return False
    props = node.get("properties", {})
    return ("kind" in props or any(_has_kind(option) for option in node.get("anyOf", []))
            or ("row" in props and _has_kind(props["row"])))


def describe_request(kind, system, schema, transcript_bytes):
    """Yes/no facts about one outgoing final, editorial or review request. Never keeps text."""
    brief_cap, contents_cap = caps(transcript_bytes)
    text = system.casefold()
    facts = {"kinds_stated": all(k in text for k in KINDS),
             "caps_stated": all(re.search(rf"(?<![0-9]){n}(?![0-9])", system) for n in (brief_cap, contents_cap)),
             "actor_rule_stated": "actor" in text and "null" in text}
    props = schema.get("properties", {})
    if kind in ("final", "editorial"):
        synthesis = props["synthesis"]["properties"]
        facts["schema_caps"] = (synthesis["overview"]["maxItems"] == brief_cap
                                and props["chapters"]["maxItems"] == contents_cap)
        facts["kind_in_schema"] = _has_kind(synthesis["overview"].get("items", {}))
    else:
        facts["kind_in_schema"] = _has_kind(props["overview"].get("items", {}))
    return facts


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def schema_sha(schema):
    """The SHA-256 of the schema as canonical JSON (sorted keys, compact, non-ASCII kept)."""
    return sha(json.dumps(schema, sort_keys=True, separators=(",", ":"), ensure_ascii=False))


def quote_nodes(node):
    """The schema of every evidence `quote` property in a response schema."""
    if isinstance(node, dict):
        if isinstance(node.get("properties"), dict) and "quote" in node["properties"]:
            yield node["properties"]["quote"]
        for value in node.values():
            yield from quote_nodes(value)
    elif isinstance(node, list):
        for value in node:
            yield from quote_nodes(value)


def quote_form(schema):
    """`selector` when every quote node is exactly the `@row` enum, `copied` when every one is a free string."""
    nodes = list(quote_nodes(schema))
    if nodes and all(node.get("enum") == ["@row"] and node.get("type") == "string" for node in nodes):
        return "selector"
    if nodes and all(node.get("type") == "string" and "enum" not in node for node in nodes):
        return "copied"
    return "mixed"


def _identifier(value, form):
    return value if isinstance(value, str) and form.fullmatch(value) else "?"


def _cited(node):
    """The row IDs an answer node cites, in order, once each (every `evidence` list below it)."""
    found = []

    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "evidence" and isinstance(item, list):
                    found.extend(_identifier(ref.get("row"), _ROW) for ref in item if isinstance(ref, dict))
                else:
                    walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(node)
    return list(dict.fromkeys(found))


def read_answer(stdout):
    """What the transport's answer says, as identifiers only; `None` when it cannot be read. Never changes it."""
    try:
        answer = json.loads(json.loads(stdout)["content"])
        edits = []
        for group in GROUPS:
            for change in answer[group]:
                edit = change["edit"]
                edits.append([group, edit if edit in _EDITS else "?", _identifier(change["id"], _DRAFT),
                              _cited(change.get("row"))])
        concepts = [_cited(item) for item in answer["concepts"]]
        return {"edits": edits, "concepts": concepts, "catalog": int(answer.get("catalog") is not None)}
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None


def review_record(rows, schema, facts):
    """The identifiers of one review request: its rows, its draft and its quote form."""
    sources = [record for record in rows if "text" in record]
    draft = rows[-1]
    return {
        "quote_form": quote_form(schema), **{name: int(bool(ok)) for name, ok in facts.items()},
        "rows": [[_identifier(r["id"], _ROW), _identifier(r["fragment"], _FRAGMENT)] for r in sources],
        "draft": {group: [[_identifier(item["id"], _DRAFT), [_identifier(f, _FRAGMENT) for f in item["fragments"]]]
                          for item in draft[group]] for group in GROUPS},
        "local_fragments": [_identifier(key, _FRAGMENT) for key in draft["local_concepts"]],
    }


class Ranges:
    """The review rows of one description, laid end to end in ordinal order."""

    def __init__(self):
        self.rows = {}

    def add(self, rows):
        for record in rows:
            if "text" in record:
                self.rows[record["id"]] = (record["fragment"], record["text"].encode("utf-8"))

    def report(self, transcript):
        ordered = sorted(self.rows, key=lambda key: int(key[1:]))
        row_ranges, fragment_ranges, offset = {}, {}, 0
        for key in ordered:
            fragment, data = self.rows[key]
            row_ranges[key] = [offset, offset + len(data)]
            first, _ = fragment_ranges.get(fragment, (offset, 0))
            fragment_ranges[fragment] = (first, offset + len(data) - 1)
            offset += len(data)
        laid = b"".join(self.rows[key][1] for key in ordered)
        return {"row_ranges": row_ranges, "fragment_ranges": {k: list(v) for k, v in fragment_ranges.items()},
                "tiled": int(bool(ordered) and laid == transcript)}


def refuse_unless_bound(packet):
    """The dispatch's model is the one configured three ways, and its endpoint the approved one."""
    models = [os.environ.get(name) for name in MODEL_VARIABLES]
    assert all(models) and len(set(models)) == 1
    assert packet["payload"]["model"] == models[0]
    assert packet["endpoint"] == ENDPOINT == os.environ.get("MEMORY_OS_SPEECH_TEXT_ENDPOINT")
    assert packet["speech"] == {"endpoint": packet["endpoint"], "model": packet["payload"]["model"]}


def install():
    real = subprocess.run
    audit = Path(os.environ["SPEECH_ACCEPTANCE_AUDIT"])
    digest = os.environ["MEMORY_OS_ALLOWED_SHA256"]
    report = {"discovery": 0, "discovery_bytes": 0, "other_calls": 0, "refused": 0, "requests": {},
              "dispatches": []}
    ranges = Ranges()
    db = Path(os.environ["DATA_DIR"])/"mdfy-pipeline"/"door.sqlite3"

    def save():
        audit.write_text(json.dumps(report))

    def checked(args, *positional, **kwargs):
        if not isinstance(args,(list,tuple)) or not args or Path(args[-1]).name != "model_transport.py":
            return real(args,*positional,**kwargs)
        record = None
        try:
            packet = json.loads(kwargs["input"])
            refuse_unless_bound(packet)
            with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as con:
                row = con.execute("SELECT note,source FROM items WHERE sha256=?", (digest,)).fetchone()
            note = json.loads(row[0])
            _, body = split_note(note["markdown"])
            transcript = "\n".join(unescape(line.split(") ",1)[1]) for line in
                                  body.split("## Transcript\n\n",1)[1].split("\n\n",1)[0].splitlines())
            system, user = packet["payload"]["messages"]
            assert (system["role"],user["role"])==("system","user")
            content = user["content"]
            rows = [json.loads(line) for line in content.splitlines()]
            assert not any(marker in content for marker in
                           (str(audit.parent), row[1], digest, "mdfy-speech-timeline-v1", "data:audio/"))
            schema = packet["payload"].get("response_format", {}).get("json_schema", {}).get("schema", {})
            shape = classify(schema)
            text = system["content"]
            # The dispatcher appends its suffix after the retry text and hint; the retry span ends there.
            body_end = len(text) - len(_SPEECH_BASE) if text.endswith(_SPEECH_BASE) else len(text)
            retry = text.find(RETRY_MARK, 0, body_end) if shape == "review" else -1
            record = {"seq": len(report["dispatches"]) + 1, "shape": shape, "characters": len(content),
                      "system_sha256": sha(text), "schema_sha256": schema_sha(schema),
                      "agreement": int(AGREEMENT_MARK in text), "second_attempt": int(retry >= 0),
                      "prefix_sha256": sha(text if retry < 0 else text[:retry] + text[body_end:])}
            bucket = report["requests"].setdefault(shape, {"calls": 0})
            bucket["calls"] += 1
            bucket["new_rule_stated"] = bucket.get("new_rule_stated", 0) + (
                "not a task" in text.casefold() and "action outcome" in text.casefold())
            if shape in ("final", "editorial", "review"):
                facts = describe_request(shape, text, schema, len(transcript.encode()))
                for name, ok in facts.items():
                    bucket[name] = bucket.get(name, 0) + bool(ok)
            if shape == "type":
                assert rows and all(set(r) == {"id", "text"} and re.fullmatch(r"L[1-9][0-9]*", str(r["id"]))
                                    and isinstance(r["text"], str) and r["text"] in transcript for r in rows)
            elif "candidate" in rows[0]:
                assert all(set(r)=={"candidate","text"} for r in rows)
                chunk = "".join(r["text"] for r in rows)
                assert chunk and chunk in transcript
                report["discovery"] += 1
                report["discovery_bytes"] += len(chunk.encode())
            else:
                for rec in rows:
                    if "text" in rec:
                        assert set(rec)=={"text","fragment","id"} and rec["text"] in transcript
                    for literal in rec.get("quotes",{}).values():
                        assert literal in transcript
                report["other_calls"] += 1
            if shape == "review":
                record.update(review_record(rows, schema, facts))
                ranges.add(rows)
                report.update(ranges.report(transcript.encode()))
            report["dispatches"].append(record)
        except Exception:
            report["refused"] += 1
            save()
            raise RuntimeError("speech audit rejected dispatch") from None
        save()
        result = real(args,*positional,**kwargs)
        if record["shape"] == "review":
            answer = read_answer(getattr(result, "stdout", None))
            record.update({"answer_unreadable": 1} if answer is None else answer)
            save()
        return result

    subprocess.run = checked
