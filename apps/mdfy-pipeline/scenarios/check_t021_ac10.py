"""SPEC-017 AC-10: a discovery call that times out is absorbed by one split (T-027). Live half.

SUPERSEDED by SPEC-072 (AC-2): there is no 90 s call limit and a timeout is no longer split; a stalled discovery
request is asked again at the same size, and a unit's second timeout ends the description. This driver asserts the
removed behaviour (`SECTION_WINDOW_SPLIT reason=model_timeout`) and reports a false failure if it is run.

Describe-only on the fictional meeting (stored item of the invented meeting) and fresh on a fictional native text of
at least 2 windows, through the controlled provider forwarding to the real model, which holds the answer to
discovery request K for 95 s (past the 90 s call limit); then also the first part request after it. Fictional
material only. Prints counts and verdicts only.

    python scenarios/check_t021_ac10.py ROOT meeting --store DIR --wav WAV [--k 1]
    python scenarios/check_t021_ac10.py ROOT text [--k 5]

Needs OPENAI_API_KEY in this process; only the provider process receives it.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_t021_criteria as c  # noqa: E402
import check_t013_describe as t13  # noqa: E402


def block(rows, name, **match):
    return c.of(rows, name, **match)


def judge_absorbed(facts, k, kept_ok):
    rows, s = facts["rows"], facts["story"]
    count = c.restated_count(rows, s["windows"], 2, 0, 1)
    failed = [r for r in block(rows, "SECTION_MODEL_FAILED", window=k) if r.get("reason") == "model_timeout"]
    split = [r for r in block(rows, "SECTION_WINDOW_SPLIT", window=k) if r.get("reason") == "model_timeout"]
    parts = c.split_parts_ok(rows, k)
    # no rejection logged for the timeout itself: none between the failure and the split
    between = []
    if failed and split:
        i, j = rows.index(failed[0]), rows.index(split[0])
        between = [r for r in rows[i:j] if r.get("block") == "SECTION_RECORD_REJECTED"]
    samesize = [r for r in block(rows, "SECTION_MODEL_RETRY", window=k) if "part" not in r]
    ok = (facts["describe"] == ["done", "described"] and s["discovery_requests"] == count["want"]
          and facts["provider_discovery"] == count["want"] and len(failed) == 1 and failed[0].get("elapsed_ms", 0) >= 90000
          and failed[0].get("child_end") in ("parent_timeout", "exit_ok") and len(split) == 1 and parts["ok"]
          and not between and not samesize and kept_ok)
    return ok, {"count": count, "got": s["discovery_requests"], "provider": facts["provider_discovery"],
                "model_failed": [{x: failed[0].get(x) for x in ("reason", "child_end", "elapsed_ms")}] if failed else [],
                "split": [{x: split[0].get(x) for x in ("window", "candidates", "split_after", "reason")}] if split else [],
                "parts": parts, "rejection_between_timeout_and_split": len(between), "same_size_retries": len(samesize),
                "base_digests_kept": kept_ok}


def judge_both(facts, k):
    rows, s = facts["rows"], facts["story"]
    part2 = [r for r in c.discovery_requests(rows) if r["window"] == k and r.get("part") == 2]
    part1 = [r for r in c.discovery_requests(rows) if r["window"] == k and r.get("part") == 1]
    failed = [r for r in block(rows, "SECTION_MODEL_FAILED", window=k) if r.get("reason") == "model_timeout"]
    ok = (facts["describe"] == ["failed", "model_timeout"] and facts["kept_equal"] and len(part1) == 1 and not part2
          and len(failed) == 2 and s["discovery_requests"] == (k - 1) + 2 and facts["guide_version"] in (None, 2))
    return ok, {"describe": facts["describe"], "kept_equal": facts["kept_equal"], "part1_requests": len(part1),
                "part2_requests": len(part2), "timeouts_logged": len(failed), "discovery_requests_in_log": s["discovery_requests"],
                "provider_rows_logged_at_completion": facts["provider_discovery"],
                "failures": s["failures"], "elapsed_ms": [r.get("elapsed_ms") for r in failed]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path)
    parser.add_argument("kind", choices=("meeting", "text"))
    parser.add_argument("--store", type=Path)
    parser.add_argument("--wav", type=Path)
    parser.add_argument("--k", type=int, default=0)
    parser.add_argument("--only", choices=("absorbed", "part-held"))
    args = parser.parse_args(argv)
    os.umask(0o077)
    root = args.root.resolve()
    root.mkdir(mode=0o700, exist_ok=True)
    if args.kind == "meeting":
        k = args.k or 1
        saved, wav = args.store.resolve(strict=True), args.wav.resolve(strict=True)
        digest = sha256(wav.read_bytes()).hexdigest()
        if args.only != "part-held":
            a = c.run_describe(root, "meeting-timeout", saved, wav, digest,
                               controlled=c.controlled_options("discovery", "--hold-discovery", str(k), "--hold-seconds", 95))
            ok, detail = judge_absorbed(a, k, a["digests_equal"] is True and a["recognition_rows"] == 0)
            t13.verdict("ac10:meeting-timeout-absorbed", ok, **detail)
        if args.only == "absorbed":
            print(json.dumps({"failed_checks": t13.FAIL}))
            return 1 if t13.FAIL else 0
        b = c.run_describe(root, "meeting-part-held", saved, wav, digest,
                           controlled=c.controlled_options("discovery", "--hold-discovery", f"{k},{k + 1}", "--hold-seconds", 95))
        ok, detail = judge_both(b, k)
        t13.verdict("ac10:meeting-first-part-held", ok, **detail)
    else:
        k = args.k or 5
        filename, data = c.text_fixture()
        control = c.fresh_run(root, "text-control-role-off", filename, data, role=False)
        if args.only != "part-held":
            a = c.fresh_run(root, "text-timeout", filename, data,
                            controlled=c.controlled_options("discovery", "--hold-discovery", str(k), "--hold-seconds", 95))
            a.update(recognition_rows=0, kept_equal=True, guide_version=None)
            ok, detail = judge_absorbed(a, k, True)
            t13.verdict("ac10:text-timeout-absorbed", ok, **detail)
        b = c.fresh_run(root, "text-part-held", filename, data,
                        controlled=c.controlled_options("discovery", "--hold-discovery", f"{k},{k + 1}", "--hold-seconds", 95))
        b.update(kept_equal=b["note"] == control["note"], guide_version=None)
        ok, detail = judge_both(b, k)
        t13.verdict("ac10:text-first-part-held", ok, **detail)
    print(json.dumps({"failed_checks": t13.FAIL}))
    return 1 if t13.FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
