"""SPEC-012 AC-2: compare the published transcript of the invented long reading with its script.

Both texts are normalized the same way: case folded, punctuation removed, every number written as words
(`2.17` becomes `two point seventeen`: the integer part as words, a point, the fractional part read as an
integer). They are split into tokens and aligned by unit-cost edit distance; among alignments of minimal
cost a match or substitution is preferred to an insertion and an insertion to a deletion, tracing back
from the end. The alignment is banded (|i - j| <= BAND) for speed, and a second run with twice the band
must give the same cost, which proves the band did not matter. The time of a transcript token is its
segment's start plus the token's share of the segment (an estimate). Prints counts and the insertions
near the failing window and its two seams; the text is the invented reading.

    python scenarios/check_t014_alignment.py NOTE.md HOST_LOG
"""
import json
from pathlib import Path
import re
import sys

import numpy as np

import check_speech_guide as guide
import speech_fixtures_v2 as fixtures
import speech_note_reader as reader

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
BAND = 600


def words(n):
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else " " + ONES[n % 10])
    if n < 1000:
        return ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + words(n % 100))
    return words(n // 1000) + " thousand" + ("" if n % 1000 == 0 else " " + words(n % 1000))


def normalize(text):
    text = re.sub(r"(\d+)\.(\d+)", lambda m: f"{words(int(m[1]))} point {words(int(m[2]))}", text)
    text = re.sub(r"\d+", lambda m: words(int(m[0])), text)
    return re.sub(r"[^a-z ]+", " ", text.casefold().replace("'", "")).split()


def align(ref, hyp, band):
    n, m, width = len(ref), len(hyp), 2 * band + 1
    big = 1 << 28
    cost = np.full((n + 1, width), big, dtype=np.int32)

    def cell(i, j):
        k = j - (i - band)
        return cost[i, k] if 0 <= k < width and 0 <= j <= m else big

    for j in range(0, min(m, band) + 1):
        cost[0, j + band] = j
    refs = np.array([hash(t) for t in ref])
    hyps = np.array([hash(t) for t in hyp])
    for i in range(1, n + 1):
        lo = i - band
        js = np.arange(lo, lo + width)
        valid = (js >= 0) & (js <= m)
        prev = cost[i - 1]
        up = np.full(width, big, dtype=np.int64)
        up[:-1] = prev[1:] + 1                      # (i-1, j): deletion
        diag = np.full(width, big, dtype=np.int64)
        diag[:] = prev + np.where(valid & (js >= 1), (hyps[np.clip(js - 1, 0, m - 1)] != refs[i - 1]).astype(np.int64), big)
        base = np.minimum(up, diag)
        base[js == 0] = np.minimum(base[js == 0], i)
        # insertion chain: D[i][j] = min over k <= j of base[k] + (j - k)
        offset = np.arange(width)
        row = np.minimum.accumulate(base - offset) + offset
        row[~valid] = big
        cost[i] = np.minimum(row, big).astype(np.int32)
    i, j, ops = n, m, []
    while i > 0 or j > 0:
        here = cell(i, j)
        if i > 0 and j > 0 and cell(i - 1, j - 1) + (ref[i - 1] != hyp[j - 1]) == here:
            ops.append(("match" if ref[i - 1] == hyp[j - 1] else "sub", i - 1, j - 1))
            i, j = i - 1, j - 1
        elif j > 0 and cell(i, j - 1) + 1 == here:
            ops.append(("ins", i, j - 1))
            j -= 1
        elif i > 0 and cell(i - 1, j) + 1 == here:
            ops.append(("del", i - 1, j))
            i -= 1
        else:
            raise RuntimeError("alignment left the band")
    return int(cell(n, m)), ops[::-1]


def main(argv=None):
    note_path, log_path = argv or sys.argv[1:3]
    note = reader.read_speech_note(Path(note_path).read_bytes())
    script = " ".join(text for _id, text in fixtures.spoken_paragraphs(55))
    ref = normalize(script)
    hyp, times = [], []
    for n, text in enumerate(note["segments"], 1):
        start, end = note["timeline"][n][:2]
        tokens = normalize(text)
        for k, token in enumerate(tokens):
            hyp.append(token)
            times.append(start + (end - start) * k / max(1, len(tokens)))
    cost, ops = align(ref, hyp, BAND)
    cost2, _ = align(ref, hyp, 2 * BAND)
    counts = {k: sum(1 for o in ops if o[0] == k) for k in ("match", "sub", "ins", "del")}
    events = [guide.parse_log_line(l) for l in Path(log_path).read_text().splitlines()]
    cores = {e["core"]: e for e in events if e and e.get("block") == "SPEECH_CORE_READY"}
    tail = cores[118]["context_start_ms"] + 28960
    seams = {"117|118": cores[118]["start_ms"], "118|119": cores[119]["start_ms"]}
    insertions = [(times[j], hyp[j]) for k, _i, j in ops if k == "ins"]
    near_tail = [(round(t), w) for t, w in insertions if abs(t - tail) <= 500]
    near_seams = {name: [(round(t), w) for t, w in insertions if abs(t - at) <= 10_000] for name, at in seams.items()}
    report = {"reference_tokens": len(ref), "transcript_tokens": len(hyp), "edit_cost": cost,
              "edit_cost_double_band": cost2, "band_irrelevant": cost == cost2, **counts,
              "tail_word_time_ms": tail, "seams_ms": seams,
              "insertions_within_0.5s_of_tail_word": near_tail,
              "insertions_within_10s_of_seam": {k: v for k, v in near_seams.items()},
              "core_segments": {c: cores[c].get("segments") for c in (117, 118, 119)},
              "verdict_tail": "pass" if not near_tail else "fail",
              "verdict_seams": "pass" if not any(near_seams.values()) else "fail"}
    print(json.dumps(report, indent=1))
    return 0 if report["verdict_tail"] == report["verdict_seams"] == "pass" and cost == cost2 else 1


if __name__ == "__main__":
    sys.exit(main())
