"""SPEC-017 AC-8 and the recorded rerun of AC-1: an unreviewable passage withholds only what it alone supports.

Real host and module service over disposable copies; fictional material only. Two providers chained on loopback:
`speech_controlled_provider.py` (the service's endpoint) in front of either `replay_provider.py record` (a recorded
run: every request goes once to the real model and is kept, one recording per run) or, in a replay run, the real
model itself, the controlled provider answering from the recording first (`--replay`). The service always sends
the real model name, so the bytes, and their digests, are the same in the recording and in the replay.

    python scenarios/check_t021_ac8.py ROOT record-text
    python scenarios/check_t021_ac8.py ROOT record-speech --fallback-store DIR --fallback-wav WAV [--runs 3]
    python scenarios/check_t021_ac8.py ROOT passes text|speech --recording FILE --counts FILE [--fallback-store DIR --fallback-wav WAV]

`record-text` and `record-speech` write recordings and provider counts under ROOT/recordings (keep them outside the
repository). `passes` replays one recording unchanged (pass A), makes the controlled provider reject the review
passage N (pass B) and passages N .. N + 3 (pass C), and judges each. Needs OPENAI_API_KEY in this process: only the
provider processes receive it. Prints counts and verdicts only.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_t021_criteria as c  # noqa: E402
import check_t013_describe as t13  # noqa: E402
import compact_note_reader  # noqa: E402
import speech_note_reader as reader  # noqa: E402

PY = sys.executable


# ---- chains ----

def record_chain(recording):
    """chain_factory: controlled passthrough -> replay_provider record -> the real model."""
    def factory(folder):
        rec_proc, rec_base = c.tool_process(
            [PY, "-B", str(HERE / "replay_provider.py"), "record", c.UPSTREAM, str(recording), "--counts",
             str(folder / "record-counts.json"), "--key-env", "UPSTREAM_KEY"], {"UPSTREAM_KEY": c.KEY or ""})
        proc, base = c.start_controlled(folder, "", "--mode", "passthrough", "--upstream", rec_base)

        def stop():
            c.stop(proc)
            c.stop(rec_proc)
        return base, stop
    return factory


def replay_chain(recording, *extra):
    """chain_factory: controlled (replay first, then the real model), with the given extra options."""
    def factory(folder):
        mode = "unknown-row" if "--unknown-row-from" in extra else "passthrough"
        proc, base = c.start_controlled(folder, c.KEY, "--mode", mode, "--upstream", c.UPSTREAM, "--replay", str(recording), *extra)
        return base, lambda: c.stop(proc)
    return factory


# ---- reading a run ----

def review_ranges(counts):
    """{row number: (start, end)} by the running sum of the recorded row byte lengths, and the total."""
    lengths = {}
    for row in counts:
        for rid, length in row.get("review_rows", []):
            if lengths.setdefault(rid, length) != length:
                raise ValueError("a row has two lengths")
    numbers = sorted(int(r[1:]) for r in lengths)
    if numbers != list(range(1, len(numbers) + 1)):
        raise ValueError("review rows are not r1..rM")
    ranges, position = {}, 0
    for n in numbers:
        ranges[n] = (position, position + lengths[f"r{n}"])
        position += lengths[f"r{n}"]
    return ranges, position


def ids_of(evidence):
    out = []
    for ids in evidence.values():
        out += [j for g in ids for j in g] if ids and isinstance(ids[0], list) else list(ids)
    return out


def items_of(kind, note_bytes):
    """[(item id, [(start, end), ...])] in the byte space of the review rows (unmarked body or transcript)."""
    if kind == "text":
        note = compact_note_reader.read_note(note_bytes)
        base = {f["id"]: f["start"] for f in note["fragments"]}  # a span's range is relative to its fragment
        def absolute(i):
            span = note["spans"][i]
            return base[span["fragment"]] + span["start"], base[span["fragment"]] + span["end"]
        return [(row["id"], [absolute(i) for i in ids_of(row["evidence"])]) for row in note["guide"]], len(note["source"])
    note = reader.read_speech_note(note_bytes)
    offset = {n: note["timeline"][n][2] for n in range(1, len(note["segments"]) + 1)}
    spans = {i: (offset[s["segment"]] + s["start"], offset[s["segment"]] + s["end"]) for i, s in note["spans"].items()}
    return [(row["id"], [spans[i] for i in ids_of(row["evidence"])]) for row in note["rows"]], note["transcript_bytes"]


def inside(ranges, low, high):
    return bool(ranges) and all(low <= s and e <= high for s, e in ranges)


def candidates(kind, note_bytes, ranges):
    items, size = items_of(kind, note_bytes)
    found = {}
    for n, (low, high) in ranges.items():
        who = [item for item, spans in items if inside(spans, low, high)]
        if who:
            found[n] = who
    return found, size, len(items)


def review_checks(rows):
    """Counts of the `check` of every review rejection, overall and by review window."""
    rejected = [r for r in rows if r.get("block") == "TEXT_SOURCE_REVIEW_REJECTED"]
    return {"total": len(rejected), "by_check": dict(Counter(r.get("check") for r in rejected)),
            "by_window": {str(w): dict(Counter(r.get("check") for r in rejected if r.get("window") == w))
                          for w in sorted({r.get("window") for r in rejected if r.get("window") is not None})}}


def sources(kind):
    return text_source() if kind == "text" else None


def text_source():
    return c.text_fixture()


def counts_path(folder):
    return folder / "provider-counts.jsonl"


# ---- recorded runs ----

def record_text(args, root):
    rec = root / "recordings"
    rec.mkdir(parents=True, exist_ok=True)
    filename, data = text_source()
    control = c.fresh_run(root, "text-control-role-off", filename, data, role=False)
    (rec / "text-base-note.md").write_text(control["note"] or "")
    recording = rec / "text-record.jsonl"
    facts = c.fresh_run(root, "text-record", filename, data, chain_factory=record_chain(recording))
    (rec / "text-record-note.md").write_text(facts["note"] or "")
    (rec / "text-record-counts.jsonl").write_text(counts_path(root / "text-record").read_text())
    s = facts["story"]
    t13.verdict("record-text", facts["describe"] == ["done", "described"], describe=facts["describe"],
                recorded_lines=len(recording.read_text().splitlines()), review=review_checks(facts["rows"]),
                windows=s["windows"], rejected_answers=len(s["rejected"]))


def record_speech(args, root):
    rec = root / "recordings"
    rec.mkdir(parents=True, exist_ok=True)
    saved, wav = args.fallback_store.resolve(strict=True), args.fallback_wav.resolve(strict=True)
    digest = sha256(wav.read_bytes()).hexdigest()
    for run in range(1, args.runs + 1):
        recording = rec / f"speech-run{run}.jsonl"
        facts = c.run_describe(root, f"ac1-run{run}", saved, wav, digest, chain_factory=record_chain(recording))
        (rec / f"speech-run{run}-counts.jsonl").write_text(counts_path(root / f"ac1-run{run}").read_text())
        s = facts["story"]
        ok = facts["describe"] == ["done", "described"] and facts["recognition_rows"] == 0 and facts["digests_equal"] is True
        reviews = of_block(facts["rows"], "TEXT_SOURCE_REVIEW_WITHHELD")
        t13.verdict(f"ac1:run{run}", ok, describe=facts["describe"], recognition_rows=facts["recognition_rows"],
                    transcript_timeline_digests_equal=facts["digests_equal"], windows=s["windows"],
                    discovery_requests=s["discovery_requests"], discovery_rejected=len(s["rejected"]),
                    retries=s["answer_retries"], splits=len(s["splits"]), review_rejections=review_checks(facts["rows"]),
                    withheld_events=len(reviews), recorded_lines=len(recording.read_text().splitlines()),
                    failures=s["failures"], model_unreachable_redispatch=s["transport_retries"])


def of_block(rows, block):
    return [r for r in rows if r.get("block") == block]


# ---- passes A, B, C ----

def run_source(args, root, name, chain):
    if args.kind == "text":
        filename, data = text_source()
        return c.fresh_run(root, name, filename, data, chain_factory=chain)
    saved, wav = args.fallback_store.resolve(strict=True), args.fallback_wav.resolve(strict=True)
    return c.run_describe(root, name, saved, wav, sha256(wav.read_bytes()).hexdigest(), chain_factory=chain)


def note_of(args, facts):
    if args.kind == "text":
        return (facts["note"] or "").encode()
    return (Path(facts["__folder"]) / "note-after.md").read_bytes()


def digests_of(kind, note_bytes):
    if kind == "text":
        return {"unmarked_body_sha256": compact_note_reader.read_note(note_bytes)["header"]["unmarked_body_sha256"]}
    h = reader.read_speech_note(note_bytes)["header"]
    return {k: h[k] for k in ("transcript_sha256", "timeline_sha256")}


def passes(args, root):
    recording, counts = args.recording.resolve(strict=True), args.counts.resolve(strict=True)
    ranges, total = review_ranges([json.loads(l) for l in counts.read_text().splitlines()])
    M = len(ranges)
    limit = min(3, max(1, M // 10))
    t13.verdict("ac8:review_passages", True, passages=M, review_bytes=total, unreviewed_limit=limit)

    def run(name, *extra):
        facts = run_source(args, root, name, replay_chain(recording, *extra))
        folder = root / name
        facts["__folder"] = str(folder)
        return facts, folder

    a, folder_a = run("pass-a")
    note_a = note_of(args, a)
    cands, size, items = candidates(args.kind, note_a, ranges)
    t13.verdict("ac8:pass-a", a["describe"] == ["done", "described"] and sum(r["review_rows"] != [] for r in []) == 0,
                describe=a["describe"], note_sha256=sha256(note_a).hexdigest(), eligible_bytes_vs_rows=[size, total],
                items=items, passages_wholly_holding_an_item=len(cands),
                review=review_checks(a["rows"]), replay_requests_from_upstream=sum(
                    1 for r in c.counts_of(folder_a) if r.get("source") == "upstream"))
    base_digests = digests_of(args.kind, note_a)
    order = sorted(cands)
    for attempt, n in enumerate(order[:3], 1):
        low, high = ranges[n]
        b, folder_b = run(f"pass-b-n{n}", "--unknown-row-from", n, "--unknown-row-count", 1)
        note_b = note_of(args, b)
        withheld = of_block(b["rows"], "TEXT_SOURCE_REVIEW_WITHHELD")
        complete = of_block(b["rows"], "TEXT_SOURCE_REVIEW_COMPLETE")
        counts_total = sum(complete[0].get(k, 0) for k in ("withheld_chapters", "withheld_overview", "withheld_outcomes", "withheld_fields")) if complete else 0
        items_b, _ = items_of(args.kind, note_b)
        leftover = [i for i, spans in items_b if inside(spans, low, high)]
        rejected = [r for r in of_block(b["rows"], "TEXT_SOURCE_REVIEW_REJECTED") if r.get("check") == "unknown_row"]
        ok = (b["describe"] == ["done", "described"] and len(withheld) == 1 and
              (withheld[0].get("start_byte"), withheld[0].get("end_byte")) == (low, high) and not leftover and counts_total >= 1
              and digests_of(args.kind, note_b) == base_digests and len(rejected) >= 2
              and rejected[-1].get("window") == rejected[-2].get("window") and rejected[-1].get("attempt") != rejected[-2].get("attempt"))  # the indivisible batch twice, after any halving
        t13.verdict(f"ac8:pass-b-attempt{attempt}", ok, passage=n, range=[low, high], describe=b["describe"],
                    withheld_events=[{k: w.get(k) for k in ("passage", "start_byte", "end_byte", "agreement_check")} for w in withheld],
                    withheld_total=counts_total, complete={k: v for k, v in (complete[0] if complete else {}).items() if k.startswith(("unreviewed", "withheld"))},
                    items_left_wholly_inside_range=leftover, unknown_row_rejections=len(rejected),
                    digests_equal_base=digests_of(args.kind, note_b) == base_digests, items_before=items, items_after=len(items_b),
                    withheld_items_expected=cands[n], review=review_checks(b["rows"]))
        if ok:
            break
        if counts_total == 0:
            print(json.dumps({"note": "B withheld nothing; explain from the log, then the next qualifying N (at most twice)"}))
    n = order[0] if order else None
    if n is not None:
        if n + 3 > M:  # fewer than four passages from N on: the last four (a deviation, recorded)
            print(json.dumps({"note": f"passages {n}..{n + 3} do not all exist (M={M}); pass C uses {M - 3}..{M}"}))
            n = M - 3
        c_run, folder_c = run(f"pass-c-n{n}", "--unknown-row-from", n, "--unknown-row-count", 4)
        rows = c_run["rows"]
        limit_rows = [i for i, r in enumerate(rows) if r.get("block") == "TEXT_SOURCE_REVIEW_REJECTED" and r.get("check") == "unreviewed_limit"]
        after = [r for r in (rows[limit_rows[0] + 1:] if limit_rows else []) if r.get("block") == "SECTION_MODEL_REQUEST"]
        kept = (c_run["describe"] == ["failed", "section_map_invalid"])
        base_equal = note_of(args, c_run) == (
            (Path(folder_c / "note-before.md").read_bytes()) if args.kind == "speech" else (args.base_note.read_bytes()))
        t13.verdict("ac8:pass-c", kept and len(limit_rows) == 1 and not after and base_equal, describe=c_run["describe"],
                    unreviewed_limit_events=len(limit_rows), requests_after_limit=len(after), base_byte_identical=base_equal,
                    passages_rejected=[n, n + 3], limit=limit, review=review_checks(rows))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path)
    parser.add_argument("command", choices=("record-text", "record-speech", "passes"))
    parser.add_argument("kind", nargs="?", choices=("text", "speech"))
    parser.add_argument("--fallback-store", type=Path)
    parser.add_argument("--fallback-wav", type=Path)
    parser.add_argument("--recording", type=Path)
    parser.add_argument("--counts", type=Path)
    parser.add_argument("--base-note", type=Path, help="text: the role-off conversion note of the same file (pass C's base)")
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args(argv)
    os.umask(0o077)
    root = args.root.resolve()
    root.mkdir(mode=0o700, exist_ok=True)
    {"record-text": record_text, "record-speech": record_speech, "passes": passes}[args.command](args, root)
    print(json.dumps({"failed_checks": t13.FAIL}))
    return 1 if t13.FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
