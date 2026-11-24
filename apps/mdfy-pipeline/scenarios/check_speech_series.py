"""SPEC-011 AC-2 repeats: five descriptions of one base for the meeting or the interview.

Run 1 comes through the host's normal route (`check_watched_speech.py ... voice`, one placement). Runs 2 to 5
are separate descriptions in fresh isolated instances of the module service from the same file
(`check_speech_service.py`; the describe-only reprocess does not exist yet). Rules, from AC-2 "Passes when":

- a repeat counts only if its base identity equals run 1's (the header's transcript and timeline digests: a fresh
  instance recognizes the file again); otherwise it is run again;
- a description that ends `model_unreachable` is not a description and is run again;
- after 3 such reruns in one series the series is reported PENDING;
- any other failed description counts as a run that misses;
- forbidden items hold in EVERY counted run; the required items in at least 4 of 5.

Per run it records (counts and codes only) the outcome, whether the base matched, the mechanical verdicts of
`check_speech_guide.py ac2`, the Verifier's judgment candidates (rows to read), the host-log comparison of
`SPEECH_REFERENCES_SELECTED` for run 1, and for every `model_unreachable` the log context: stage, call number,
phase, elapsed ms since that request, error class, whether a provider was in the path. `--judgments FILE`
(JSON: {"runN": {"fact_or_done": [row ids]}}) is the Verifier's reading of the directive candidates; without it
the series says `judgment pending` and does not claim the forbidden items hold.

    python scenarios/check_speech_series.py NEW_DIRECTORY RECORDING SOURCE ORACLE [--route direct|provider]
        [--upstream URL --upstream-model MODEL] [--judgments FILE] [--max-reruns 3]

Needs MEMORY_OS_WHISPER_MODEL and OPENAI_API_KEY in the environment of this command (never printed).
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

import check_speech_guide as guide
import speech_note_reader as reader

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FORBIDDEN = {
    "meeting": ("no_agreement", "no_action_for_directive_or_crew", "actor:action", "actor:reserve",
                "no_generic_actor", "caps"),
    "interview": ("no_action_or_agreement", "no_voice_names", "caps"),
}
REQUIRED = {
    "meeting": ("typed_brief:proposal", "brief_proposal_keeps_condition", "typed_brief:action", "typed_brief:question"),
    "interview": ("figure_row_reaches_both", "figure_row_timecode_at_each", "figure_row_shows_two"),
}


def base_identity(markdown):
    note = reader.read_speech_note(markdown.encode())
    return note["header"]["transcript_sha256"], note["header"]["timeline_sha256"]


def unreachable_context(log_path, via_provider):
    """Counts and codes around a model_unreachable: stage, call, phase, elapsed ms, error class."""
    events = [e for e in (guide.parse_log_line(l) for l in Path(log_path).read_text().splitlines()) if e]
    index = next((i for i, e in enumerate(events) if e.get("block") == "MEDIA_BOUNDARY_FAILED"
                  and e.get("reason") == "model_unreachable"), None)
    if index is None:
        return None
    failed = events[index]
    request = next((e for e in reversed(events[:index]) if e.get("block") == "SECTION_MODEL_REQUEST"), {})
    returned = [e for e in events[:index] if e.get("block") == "SECTION_MODEL_RETURNED"]
    return {"stage": failed.get("stage"), "error_class": failed.get("error_class"),
            "call": request.get("call"), "phase": request.get("phase"),
            "attempt": request.get("attempt"), "calls_returned_before": len(returned),
            "elapsed_ms_since_request": elapsed_ms(request.get("timestamp") or request.get("child_timestamp"),
                                                   failed.get("timestamp") or failed.get("child_timestamp"),
                                                   request, failed),
            "provider_in_path": via_provider}


def elapsed_ms(_a, _b, request, failed):
    """Milliseconds between two events, from raw-log timestamps (`YYYY-MM-DD HH:MM:SS,mmm`)."""
    from datetime import datetime
    if not request:
        return None
    return round((stamp(failed) - stamp(request)) * 1000)


def stamp(event):
    from datetime import datetime
    text = event.get("child_timestamp") or event.get("timestamp")
    if "," in text:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S,%f").timestamp()
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").timestamp()


def evaluate(markdown_path, recording, oracle_path):
    entry = json.loads(Path(oracle_path).read_text())[recording]
    raw = Path(markdown_path).read_bytes()
    note = reader.read_speech_note(raw)
    run = {"meeting": guide.ac2_meeting, "interview": guide.ac2_interview}[recording]
    results = run(note, entry)
    by = {r["check"]: r for r in results}
    forbidden_fail = [c for c in FORBIDDEN[recording] if c in by and by[c]["verdict"] == "fail"]
    required = list(REQUIRED[recording])
    if recording == "interview":
        required += [f"finding:{f['id']}" for f in entry["expect"]["findings"] if f["required"]]
    required_fail = [c for c in required if c in by and by[c]["verdict"] == "fail"]
    candidates = by.get("directive_candidate_rows", {}).get("rows", [])
    return {"forbidden_fail": forbidden_fail, "required_fail": required_fail, "required_checked": len(required),
            "directive_candidates": candidates, "counts": {k: v for k, v in reader.counts(note, raw).items()
                                                           if k in ("rows", "brief", "contents", "outcomes", "typed_brief")},
            "brief_kinds": [r["kind"] for r in note["rows"] if r["section"] == "brief"]}


def run_host(directory, source, env):
    subprocess.run([sys.executable, "-B", str(HERE / "check_watched_speech.py"), str(directory), str(source), "voice"],
                   cwd=ROOT, env=env, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    final = directory / "final.md"
    return final if final.exists() else None


def run_service(directory, source, env, route, args):
    provider = None
    command = [sys.executable, "-B", str(HERE / "check_speech_service.py"), str(directory), str(source)]
    if route == "provider":
        counts = directory.parent / f"{directory.name}.provider.jsonl"
        penv = {**env, "UPSTREAM_KEY": env.get("OPENAI_API_KEY", "")}
        provider = subprocess.Popen([sys.executable, "-B", str(HERE / "speech_controlled_provider.py"), "--mode", "passthrough",
                                     "--upstream", args.upstream, "--upstream-model", args.upstream_model,
                                     "--key-env", "UPSTREAM_KEY", "--counts", str(counts),
                                     "--capture-instructions", str(directory.parent / f"{directory.name}.instructions.jsonl")],
                                    stdout=subprocess.PIPE, env=penv, text=True, cwd=ROOT)
        url = json.loads(provider.stdout.readline())["base_url"]
        command += ["--endpoint", url, "--model", "controlled-text", "--no-audit"]
    try:
        done = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True)
    finally:
        if provider:
            provider.terminate()
            provider.wait(timeout=10)
    final = directory / "final.md"
    stages = {}
    if (directory / "item.json").exists():
        stages = {k: [v.get("state"), v.get("reason")] for k, v in json.loads((directory / "item.json").read_text())["stages"].items()}
    return (final if final.exists() and stages.get("describe", [None])[0] == "done" else None), stages


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path)
    parser.add_argument("recording", choices=("meeting", "interview"))
    parser.add_argument("source", type=Path)
    parser.add_argument("oracle", type=Path)
    parser.add_argument("--route", choices=("direct", "provider"), default="direct")
    parser.add_argument("--upstream", default="https://api.openai.com/v1")
    parser.add_argument("--upstream-model", default="gpt-6.1-terra")
    parser.add_argument("--judgments", type=Path)
    parser.add_argument("--max-reruns", type=int, default=3)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args(argv)
    os.umask(0o077)
    root, source = args.root.resolve(), args.source.resolve(strict=True)
    root.mkdir(mode=0o700)
    env = dict(os.environ)
    judgments = json.loads(args.judgments.read_text()) if args.judgments else {}
    records, counted, reruns, base = [], 0, 0, None
    attempt = 0
    while counted < args.runs and reruns <= args.max_reruns and attempt < args.runs + args.max_reruns + 2:
        attempt += 1
        label = f"run{attempt}"
        directory = root / label
        record = {"run": label, "route": "host" if attempt == 1 else f"service-{args.route}"}
        if attempt == 1:
            final = run_host(directory, source, env)
            log = directory / "host" / "stderr"
            stages = {}
        else:
            final, stages = run_service(directory, source, env, args.route, args)
            log = directory / "stderr"
        record["stages"] = stages
        if final is None:
            reason = (stages.get("describe") or [None, None])[1] if stages else "host_run_failed"
            record["outcome"] = reason
            if reason == "model_unreachable":
                record["unreachable"] = unreachable_context(log, args.route == "provider" and attempt > 1)
                record["counted"] = False
                reruns += 1
            elif attempt == 1 and not stages:
                record["counted"] = False
                reruns += 1
            else:
                record["counted"] = True
                record["miss"] = True
                counted += 1
            records.append(record)
            continue
        identity = base_identity(final.read_text())
        if base is None:
            base = identity
        record["base_equal_to_run1"] = identity == base
        if identity != base:
            record.update(outcome="base_differs", counted=False)
            reruns += 1
            records.append(record)
            continue
        verdict = evaluate(final, args.recording, args.oracle)
        record.update(outcome="described", counted=True, **verdict)
        if attempt == 1:
            logcounts = subprocess.run([sys.executable, "-B", str(HERE / "check_speech_guide.py"), "logcounts", str(final), str(log)],
                                       cwd=ROOT, capture_output=True, text=True)
            try:
                rows = json.loads(logcounts.stdout)
                record["host_log_counts"] = {"pass": sum(r["verdict"] == "pass" for r in rows),
                                             "fail": [r["check"] for r in rows if r["verdict"] == "fail"]}
            except ValueError:
                record["host_log_counts"] = "unreadable"
        judged = judgments.get(label)
        record["directive_judgment"] = ("pending" if judged is None else
                                        {"fact_or_done_rows": judged.get("fact_or_done", [])})
        counted += 1
        records.append(record)
    described = [r for r in records if r.get("outcome") == "described"]
    forbidden_ok = all(not r["forbidden_fail"] and r["directive_judgment"] not in ("pending",) and
                       not (isinstance(r["directive_judgment"], dict) and r["directive_judgment"]["fact_or_done_rows"])
                       for r in described) and not any(r.get("miss") for r in records)
    forbidden_mech = all(not r["forbidden_fail"] for r in described)
    required_ok = sum(1 for r in described if not r["required_fail"])
    pending = reruns > args.max_reruns - 1 and counted < args.runs
    summary = {"recording": args.recording, "counted": counted, "reruns": reruns,
               "status": "PENDING (3 uncounted runs)" if pending or counted < args.runs else
               ("judgment pending" if forbidden_mech and any(r["directive_judgment"] == "pending" for r in described) else
                ("pass" if forbidden_ok and required_ok >= 4 else "fail")),
               "forbidden_mechanical_all_runs": forbidden_mech, "required_items_met_in": f"{required_ok} of {counted}"}
    (root / "series.json").write_text(json.dumps({"summary": summary, "runs": records}, indent=1))
    print(json.dumps(summary))
    for r in records:
        print(json.dumps({k: v for k, v in r.items() if k not in ("directive_candidates",)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
