"""Live acceptance observer. Verify provider input in memory and persist counts only."""
from contextlib import closing
from html import unescape
import re
import json
import os
from pathlib import Path
import sqlite3
import subprocess

from memory_os.notes import split_note


KINDS = ("agreement", "proposal", "goal", "action", "open_question")


def caps(transcript_bytes):
    return min(12, 2 + transcript_bytes // 1000), min(24, 2 + transcript_bytes // 500)


def classify(schema):
    """Request type from the response schema's shape: discovery or other, intermediate, final,
    editorial or review."""
    props = schema.get("properties", {})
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


def install():
    real = subprocess.run
    audit = Path(os.environ["SPEECH_ACCEPTANCE_AUDIT"])
    digest = os.environ["MEMORY_OS_ALLOWED_SHA256"]
    report = {"discovery": 0, "discovery_bytes": 0, "other_calls": 0, "refused": 0, "requests": {}}
    db = Path(os.environ["DATA_DIR"])/"mdfy-pipeline"/"door.sqlite3"

    def checked(args, *positional, **kwargs):
        if not isinstance(args,(list,tuple)) or not args or Path(args[-1]).name != "model_transport.py":
            return real(args,*positional,**kwargs)
        try:
            packet = json.loads(kwargs["input"])
            assert packet["endpoint"]=="https://api.openai.com/v1"
            assert packet["payload"]["model"]=="gpt-6.1-terra"
            assert packet["speech"]=={"endpoint":packet["endpoint"],"model":packet["payload"]["model"]}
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
            bucket = report["requests"].setdefault(shape, {"calls": 0})
            bucket["calls"] += 1
            bucket["new_rule_stated"] = bucket.get("new_rule_stated", 0) + (
                "not a task" in system["content"].casefold() and "action outcome" in system["content"].casefold())
            if shape in ("final", "editorial", "review"):
                for name, ok in describe_request(shape, system["content"], schema,
                                                 len(transcript.encode())).items():
                    bucket[name] = bucket.get(name, 0) + bool(ok)
            if "candidate" in rows[0]:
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
        except Exception:
            report["refused"] += 1
            audit.write_text(json.dumps(report))
            raise RuntimeError("speech audit rejected dispatch") from None
        audit.write_text(json.dumps(report))
        return real(args,*positional,**kwargs)

    subprocess.run = checked
