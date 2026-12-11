"""Reconstruct what a run did from its LOG ALONE (AC-7): stages reached, route, outcome, last good boundary.

Reads the service's raw log (`[IMP:n][function][BLOCK] key=value ...`) or the host's JSON lines and prints one
JSON summary of counts and codes. It never prints a value that is not a count, a digest prefix or a code.

    python scenarios/log_story.py LOG
"""
import json
from pathlib import Path
import sys

import re

STAGES = ("MEDIA_STREAM_SELECTED", "SPEECH_CORE_READY", "SPEECH_TIMELINE_VALIDATED", "DESCRIPTION_DECIDED",
          "SPEECH_DESCRIPTION_AUTHORIZED", "SECTION_MODEL_REQUEST", "SECTION_MODEL_RETURNED",
          "TEXT_SYNTHESIS_VALIDATED", "TEXT_SOURCE_REVIEW_VALIDATED", "SPEECH_REFERENCES_SELECTED",
          "SPEECH_GUIDE_VALIDATED", "RESULT_COMMITTED")



def parse_log_line(line):
    """One event of a log line: the host's JSON form or the service's raw `[IMP:n][function][BLOCK] k=v` form."""
    if line.startswith("{"):
        try:
            return json.loads(line)
        except ValueError:
            return None
    m = re.search(r"\[IMP:(\d+)\]\[([a-z_]+)\]\[([A-Z_]+)\] (.*)$", line)
    if not m:
        return None
    event = {"importance": int(m[1]), "function": m[2], "block": m[3]}
    for fact in m[4].split(" "):
        key, _, value = fact.partition("=")
        if key:
            event[key] = int(value) if value.isdigit() else value
    return event


def story(path):
    events = [e for e in (parse_log_line(l) for l in Path(path).read_text().splitlines()) if e]
    reached = {}
    for e in events:
        if e["block"] in STAGES:
            reached[e["block"]] = reached.get(e["block"], 0) + 1
    results = [{k: e.get(k) for k in ("step", "outcome", "reason", "ms") if k in e}
               for e in events if e["block"] == "RESULT_COMMITTED"]
    failures = [{k: e.get(k) for k in ("stage", "reason", "error_class")}
                for e in events if e["block"] == "MEDIA_BOUNDARY_FAILED"]
    skips = [{"reason": e.get("reason")} for e in events if e["block"] == "SPEECH_DESCRIPTION_SKIPPED"]
    requests = [e for e in events if e["block"] == "SECTION_MODEL_REQUEST"]
    phases = {}
    for e in requests:
        phases[e.get("phase", "?") + ("_review" if e.get("source_review") else "")] = \
            phases.get(e.get("phase", "?") + ("_review" if e.get("source_review") else ""), 0) + 1
    last_good = None
    if failures:
        index = next(i for i, e in enumerate(events) if e["block"] == "MEDIA_BOUNDARY_FAILED")
        last_good = next((e["block"] for e in reversed(events[:index])
                          if e["block"] in STAGES and e.get("importance", 0) < 10), None)
    route = {"recognition": reached.get("SPEECH_CORE_READY", 0) > 0,
             "describe_decided": next((e.get("describe_due") for e in events if e["block"] == "DESCRIPTION_DECIDED"), None),
             "authorized": reached.get("SPEECH_DESCRIPTION_AUTHORIZED", 0) > 0}
    return {"stages_reached": reached, "route": route, "model_requests_by_phase": phases,
            "results": results, "failures": failures, "skips": skips, "last_good_boundary_before_failure": last_good,
            "describe_ms": next((r["ms"] for r in results if r.get("step") == "describe"), None)}


if __name__ == "__main__":
    print(json.dumps(story(sys.argv[1]), indent=1))
