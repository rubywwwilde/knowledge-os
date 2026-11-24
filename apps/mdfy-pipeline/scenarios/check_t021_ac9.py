"""SPEC-017 AC-9: an ambiguous review quote is named and retried with a hint to extend it; and the valid-run check.

Real host and service over disposable copies of the stored failed item of the invented 112-minute reading
(describe-only). Fictional material only.

    python scenarios/check_t021_ac9.py ROOT live --fallback-store DIR --fallback-wav WAV [--runs 3]
    python scenarios/check_t021_ac9.py ROOT replay --recording FILE --fallback-store DIR --fallback-wav WAV

`live`: each run is recorded (controlled provider in front of `replay_provider.py record`) and the controlled
provider captures the system text of every request. The capture is read for the presence of the extend hint
(the row ID and the count only) and then deleted; the record keeps booleans, counts and digests. `replay`: one
recording of an earlier run is replayed through the code as it is now (replay first, the real model for what the
recording lacks); it reports how many requests were served from the recording and forwards, and for every forwarded
request what it was (a retry after a rejection, or a later request).
Needs OPENAI_API_KEY in this process; only the provider processes receive it. Prints counts and verdicts only.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_t021_criteria as c  # noqa: E402
import check_t021_ac8 as a8  # noqa: E402
import check_t013_describe as t13  # noqa: E402

HINT = re.compile(r"The quote you cited in row (r\d+) occurs (\d+) times in that row\. "
                  r"Extend it with adjacent words of the same row until it occurs only once\.")
NEW_CODES = {"quote_not_found", "quote_ambiguous", "row_quote_invalid"}


def captured_chain(recording):
    def factory(folder):
        rec_proc, rec_base = c.tool_process(
            [sys.executable, "-B", str(HERE / "replay_provider.py"), "record", c.UPSTREAM, str(recording), "--counts",
             str(folder / "record-counts.json"), "--key-env", "UPSTREAM_KEY"], {"UPSTREAM_KEY": c.KEY or ""})
        proc, base = c.start_controlled(folder, "", "--mode", "passthrough", "--upstream", rec_base,
                                        "--capture-instructions", str(folder / "system-capture.jsonl"))

        def stop():
            c.stop(proc)
            c.stop(rec_proc)
        return base, stop
    return factory


def review_requests(rows):
    """Call numbers of the review requests in order."""
    return [r["call"] for r in rows if r.get("block") == "SECTION_MODEL_REQUEST" and r.get("source_review")]


def analyse(rows, systems):
    """systems: the system texts of the review requests in order. Per rejection: its check; per ambiguous first
    rejection: the retry's hint and whether the retry cured it."""
    order = []
    index = -1
    rejected = []
    for r in rows:
        if r.get("block") == "SECTION_MODEL_REQUEST" and r.get("source_review"):
            index += 1
        if r.get("block") == "TEXT_SOURCE_REVIEW_REJECTED":
            rejected.append({"window": r.get("window"), "attempt": r.get("attempt"), "check": r.get("check"), "request": index})
    by_check = {}
    for r in rejected:
        by_check[r["check"]] = by_check.get(r["check"], 0) + 1
    firsts = [r for r in rejected if r["check"] == "quote_ambiguous" and r["attempt"] == 1]
    hinted, cured = 0, 0
    for r in firsts:
        retry = r["request"] + 1
        text = systems[retry] if retry < len(systems) else ""
        m = HINT.search(text)
        hinted += bool(m and int(m.group(2)) >= 2)
        second = [x for x in rejected if x["window"] == r["window"] and x["attempt"] == 2 and x["request"] == retry]
        cured += not second
    return {"rejections": len(rejected), "by_check": by_check, "ambiguous_first": len(firsts),
            "retries_with_hint": hinted, "ambiguous_cured_by_retry": cured,
            "old_code_left": by_check.get("quote_mismatch", 0), "uncoded": [r for r in rejected if not r["check"]]}


def live(args, root):
    rec = root / "recordings"
    rec.mkdir(parents=True, exist_ok=True)
    saved, wav = args.fallback_store.resolve(strict=True), args.fallback_wav.resolve(strict=True)
    digest = sha256(wav.read_bytes()).hexdigest()
    totals = {"ambiguous_first": 0, "cured": 0}
    done = 0
    for run in range(1, args.runs + 1):
        recording = rec / f"run{run}.jsonl"
        facts = c.run_describe(root, f"ac9-run{run}", saved, wav, digest, chain_factory=captured_chain(recording))
        folder = root / f"ac9-run{run}"
        capture = folder / "system-capture.jsonl"
        systems = [json.loads(l)["system"] for l in capture.read_text().splitlines() if json.loads(l).get("shape") == "review"]
        digests = [sha256(s.encode()).hexdigest()[:12] for s in systems]
        capture.unlink()  # system text only, but the record keeps digests and booleans
        (folder / "system-digests.json").write_text(json.dumps(digests))
        (rec / f"run{run}-counts.jsonl").write_text((folder / "provider-counts.jsonl").read_text())
        report = analyse(facts["rows"], systems)
        ok_run = facts["describe"] == ["done", "described"]
        done += ok_run
        ok = (ok_run and report["old_code_left"] == 0 and not report["uncoded"] and set(report["by_check"]) <= NEW_CODES
              and report["retries_with_hint"] == report["ambiguous_first"])
        t13.verdict(f"ac9:run{run}", ok, describe=facts["describe"], recognition_rows=facts["recognition_rows"],
                    review_requests=len(systems), **report)
        totals["ambiguous_first"] += report["ambiguous_first"]
        totals["cured"] += report["ambiguous_cured_by_retry"]
    t13.verdict("ac9:summary", done == args.runs, runs_done=done,
                ambiguous_first_rejections=totals["ambiguous_first"], cured_by_the_retry=totals["cured"],
                before="10 of 17")


def replay(args, root):
    saved, wav = args.fallback_store.resolve(strict=True), args.fallback_wav.resolve(strict=True)
    digest = sha256(wav.read_bytes()).hexdigest()
    recording = args.recording.resolve(strict=True)
    facts = c.run_describe(root, "replay-run", saved, wav, digest, chain_factory=a8.replay_chain(recording))
    folder = root / "replay-run"
    counts = [json.loads(l) for l in (folder / "provider-counts.jsonl").read_text().splitlines()]
    forwarded = [r for r in counts if r.get("source") == "upstream"]
    served = [r for r in counts if r.get("source") == "replay"]
    # what each forwarded request was: its host-log request (by order) and whether a rejection came just before it
    rows = facts["rows"]
    requests = [r for r in rows if r.get("block") == "SECTION_MODEL_REQUEST"]
    kinds = {}
    previous_rejected = False
    ordered = []
    for r in rows:
        if r.get("block") == "TEXT_SOURCE_REVIEW_REJECTED":
            previous_rejected = (r.get("window"), r.get("attempt"))
        elif r.get("block") == "SECTION_MODEL_REQUEST":
            ordered.append((r, previous_rejected))
            previous_rejected = False
    labelled = []
    for (r, after), row in zip(ordered, counts):
        labelled.append({"request": row["request"], "source": row.get("source"),
                         "retry_after_rejection": bool(after), "attempt": r.get("attempt"), "window": r.get("window")})
    odd = [x for x in labelled if x["source"] == "upstream" and not x["retry_after_rejection"]]
    t13.verdict("ac9:replay", facts["describe"] == ["done", "described"], describe=facts["describe"],
                requests=len(counts), served_from_recording=len(served), forwarded=len(forwarded),
                forwarded_that_are_retries_after_a_rejection=len(forwarded) - len(odd),
                forwarded_not_retries=odd, rejections=analyse(rows, [""] * 400)["by_check"])
    (folder / "labelled-requests.json").write_text(json.dumps(labelled, indent=1))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path)
    parser.add_argument("command", choices=("live", "replay"))
    parser.add_argument("--fallback-store", type=Path, required=True)
    parser.add_argument("--fallback-wav", type=Path, required=True)
    parser.add_argument("--recording", type=Path)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args(argv)
    os.umask(0o077)
    root = args.root.resolve()
    root.mkdir(mode=0o700, exist_ok=True)
    {"live": live, "replay": replay}[args.command](args, root)
    print(json.dumps({"failed_checks": t13.FAIL}))
    return 1 if t13.FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
