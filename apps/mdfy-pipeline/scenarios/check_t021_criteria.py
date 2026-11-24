"""SPEC-017 (T-021) acceptance driver, AC-1 to AC-7. Prints counts and verdicts only; keeps evidence under ROOT.

Real host (`pnpm start`) and module service over disposable copies; the controlled provider
(`speech_controlled_provider.py`) and the replay provider (`replay_provider.py`) are separate loopback
processes reached through the ordinary endpoint settings. Fictional material only. Nothing here runs without
the build applied; `check_t021_selftest.py` tests the tools and the verdict functions without the product.

    python scenarios/check_t021_criteria.py ROOT ac1 --fallback-store DIR --fallback-wav WAV
    python scenarios/check_t021_criteria.py ROOT ac2 --fallback-store DIR --fallback-wav WAV [--cases k1 k2 every ...]
    python scenarios/check_t021_criteria.py ROOT ac3 [--cases a b]
    python scenarios/check_t021_criteria.py ROOT ac4 --old-source DIR/src --meeting-wav WAV --replay-dir DIR
    python scenarios/check_t021_criteria.py ROOT ac5 --meeting-store DIR --meeting-wav WAV
    python scenarios/check_t021_criteria.py ROOT ac6 --logs-root ROOT_OF_AC2_AND_AC3_RUNS
    python scenarios/check_t021_criteria.py ROOT ac7 --module-tests FILE [FILE ...]

`--fallback-store` is the saved host folder of the failed run (its converted item); `--meeting-store` a host
folder of the converted and described invented meeting (as made by `check_watched_speech.py ROOT SRC voice`).
Cases that forward to the real model need OPENAI_API_KEY in THIS process: only the provider process (or, for
the real-model runs of AC-1, the host) receives it; it is never printed or written.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_t013_describe as t13  # noqa: E402  (helpers: copy_store, configure, post, state, wait_final, ...)
from check_host_pipeline import MODEL_VARIABLES, Host  # noqa: E402
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from check_watched_speech import await_result, place_source  # noqa: E402
import speech_note_reader as reader  # noqa: E402

KEY = os.environ.get("OPENAI_API_KEY")  # kept once: t13.configure removes it from the environment for the host
UPSTREAM = "https://api.openai.com/v1"
MODEL = "gpt-6.1-terra"
NEW_EVENTS = {  # SPEC-017 "Logs": keys every relayed line must carry
    "SECTION_RECORD_REJECTED": {"phase", "window", "record", "check", "field", "rule"},
    "SECTION_WINDOW_SPLIT": {"phase", "window", "candidates", "split_after", "reason"},
    "SECTION_MODEL_FAILED": {"call", "reason", "elapsed_ms", "child_end"},
}
RETRY_KEYS = {"call", "phase", "window", "candidates", "source_characters", "reason"}
ANSWER_RETRY_KEYS = RETRY_KEYS | {"check", "attempt"}


def verdict(name, ok, **fields):
    return t13.verdict(name, ok, **fields)


# ---- pure functions over a host log (a list of dict rows) and provider counts: tested by the selftest ----

def of(rows, block, **match):
    return [r for r in rows if r.get("block") == block and all(r.get(k) == v for k, v in match.items())]


def discovery_requests(rows):
    return of(rows, "SECTION_MODEL_REQUEST", phase="discovery")


def story(rows):
    """What the log alone says about discovery: windows, requests per window, rejections, retries, splits, outcome."""
    requests = discovery_requests(rows)
    windows = sorted({r["window"] for r in requests})
    per_window = {w: len([r for r in requests if r["window"] == w]) for w in windows}
    rejected = [{k: r.get(k) for k in ("window", "part", "record", "check", "field", "rule", "attempt")}
                for r in of(rows, "SECTION_RECORD_REJECTED")]
    answer_retries = [r for r in of(rows, "SECTION_MODEL_RETRY") if r.get("reason") == "section_map_invalid"]
    transport_retries = [r for r in of(rows, "SECTION_MODEL_RETRY") if r.get("reason") == "model_unreachable"]
    splits = [{k: r.get(k) for k in ("window", "candidates", "split_after", "reason")}
              for r in of(rows, "SECTION_WINDOW_SPLIT")]
    failed = [r for r in rows if r.get("block") in ("DESCRIPTION_FAILED", "MEDIA_BOUNDARY_FAILED")]
    committed = [r for r in of(rows, "RESULT_COMMITTED") if r.get("step") == "describe"]
    return {"windows": len(windows), "discovery_requests": len(requests), "requests_per_window": per_window,
            "rejected": rejected, "answer_retries": len(answer_retries), "transport_retries": len(transport_retries),
            "splits": splits, "validated": len(of(rows, "SECTION_WINDOW_VALIDATED")),
            "failures": [{k: r.get(k) for k in ("block", "stage", "reason")} for r in failed],
            "describe": [{k: r.get(k) for k in ("outcome", "reason", "ms")} for r in committed],
            "recognition_rows": len(of(rows, "SPEECH_CORE_READY"))}


def split_parts_ok(rows, window):
    """The split of one window is exact: sizes m and n - m; the two parts' PREPARED lines meet at the cut; each part
    has a SECTION_WINDOW_VALIDATED with at least one fragment."""
    first = [r for r in discovery_requests(rows) if r["window"] == window and "part" not in r]
    parts = {p: [r for r in discovery_requests(rows) if r["window"] == window and r.get("part") == p] for p in (1, 2)}
    splits = [r for r in of(rows, "SECTION_WINDOW_SPLIT") if r.get("window") == window]
    if not first or len(splits) != 1 or not parts[1] or not parts[2]:
        return {"ok": False, "reason": "missing split, part or first request"}
    n, m = first[0]["candidates"], splits[0]["split_after"]
    sizes = parts[1][0]["candidates"] == m and parts[2][0]["candidates"] == n - m and m == n // 2
    prepared = {p: of(rows, "SECTION_WINDOW_PREPARED", window=window, part=p) for p in (1, 2)}
    meet = bool(prepared[1] and prepared[2]) and prepared[1][0]["stream_end"] == prepared[2][0]["stream_start"]
    validated = {p: [r for r in of(rows, "SECTION_WINDOW_VALIDATED", window=window, part=p) if r.get("fragments", 0) >= 1]
                 for p in (1, 2)}
    return {"ok": bool(sizes) and meet and bool(validated[1]) and bool(validated[2]), "n": n, "split_after": m,
            "part_candidates": [parts[1][0]["candidates"], parts[2][0]["candidates"]], "meet_at_the_cut": meet,
            "cut": prepared[2][0]["stream_start"] if prepared[2] else None,
            "parts_validated_with_fragments": [bool(validated[1]), bool(validated[2])]}


def restated_count(rows, windows, forced_requests, forced_retries, forced_splits):
    """SPEC-017 AC-2: discovery requests = windows + F + R; R = 1 per other discovery SECTION_MODEL_RETRY, 2 per other split."""
    retries = [r for r in of(rows, "SECTION_MODEL_RETRY") if r.get("phase") == "discovery"]
    splits = of(rows, "SECTION_WINDOW_SPLIT")
    other_retries, other_splits = len(retries) - forced_retries, len(splits) - forced_splits
    return {"windows": windows, "F": forced_requests, "R": other_retries + 2 * other_splits,
            "want": windows + forced_requests + other_retries + 2 * other_splits}


def check_k(facts, k, window=5, family="fragments", note_fragment_starts=None):
    """AC-2, k invalid answers in a row for the first request of `window` (restated)."""
    s = facts["story"]
    count = restated_count(facts["rows"], s["windows"], 1 if k == 1 else 3, 1, 0 if k == 1 else 1)
    field = ("summary", "fragment_fields") if family == "fragments" else ("title", "metadata")
    first = [r for r in s["rejected"] if r["window"] == window and not r.get("part")]
    ok = (facts["describe"] == ["done", "described"] and s["discovery_requests"] == count["want"]
          and facts["provider_discovery"] == count["want"] and len(first) >= 1
          and first[0]["record"] == 1 and first[0]["field"] == field[0] and first[0]["rule"] == "blank"
          and first[0]["check"] == field[1] and s["answer_retries"] >= 1 and facts["recognition_rows"] == 0)
    detail = {"count": count, "got": s["discovery_requests"], "provider": facts["provider_discovery"],
              "first_rejection": first[:1], "answer_retries": s["answer_retries"], "splits": s["splits"]}
    if k == 2:
        parts = split_parts_ok(facts["rows"], window)
        ok = ok and parts["ok"] and len(s["splits"]) >= 1
        detail["parts"] = parts
        if note_fragment_starts is not None:
            marker = parts.get("cut") in note_fragment_starts
            detail["fragment_marker_at_cut"] = marker
            ok = ok and marker
    return ok, detail


def check_every(facts, window=5):
    s = facts["story"]
    per = s["requests_per_window"].get(window)
    ok = (facts["describe"] == ["failed", "section_map_invalid"] and per == 4
          and facts["provider_discovery"] == (window - 1) + 4 and facts["kept_equal"] and facts["guide_version"] is None
          and max(s["requests_per_window"]) == window)
    return ok, {"requests_for_window": per, "provider_discovery": facts["provider_discovery"],
                "kept_equal": facts["kept_equal"], "guide_version": facts["guide_version"], "splits": s["splits"]}


def check_truncated_discovery(facts, window=5):
    s = facts["story"]
    count = restated_count(facts["rows"], s["windows"], 2, 0, 1)
    rej = [r for r in s["rejected"] if r["window"] == window and r.get("check") == "answer_truncated"]
    retried = [r for r in of(facts["rows"], "SECTION_MODEL_RETRY", window=window)
               if r.get("reason") == "section_map_invalid" and "part" not in r]
    ok = (facts["describe"] == ["done", "described"] and s["discovery_requests"] == count["want"]
          and len(rej) == 1 and rej[0]["rule"] == "truncated" and rej[0]["field"] == "answer" and not retried
          and len(s["splits"]) >= 1 and s["splits"][0]["reason"] == "model_answer_truncated")
    return ok, {"count": count, "requests": s["discovery_requests"], "rejection": rej, "same_size_retries": len(retried),
                "splits": s["splits"]}


def check_truncated_final(facts):
    result = facts.get("result") or {}
    ok = (facts["describe"] == ["failed", "model_answer_truncated"] and facts["kept_equal"]
          and result.get("ok") is True and (result.get("describe") or {}).get("reason") == "model_answer_truncated")
    return ok, {"describe": facts["describe"], "kept_equal": facts["kept_equal"], "host_ok": result.get("ok"),
                "host_describe": result.get("describe")}


def check_budget(facts, deadline=False):
    s = facts["story"]
    committed = s["describe"][0] if s["describe"] else {}
    budget = [f for f in s["failures"] if f["reason"] == "model_budget"]
    ok = (facts["describe"] == ["failed", "model_budget"] and len(budget) == 1 and facts["kept_equal"]
          and facts["guide_version"] is None and facts["final"])
    if deadline:
        ok = ok and committed.get("ms") is not None and committed["ms"] <= 1_205_000
    else:
        requests = len(of(facts["rows"], "SECTION_MODEL_REQUEST"))
        ok = ok and requests == 128 and facts["provider_requests"] == 128
    return ok, {"describe": facts["describe"], "model_requests_in_log": len(of(facts["rows"], "SECTION_MODEL_REQUEST")),
                "provider_requests": facts["provider_requests"], "describe_ms": committed.get("ms"),
                "terminal_events": budget, "kept_equal": facts["kept_equal"], "final": facts["final"]}


def check_drops(control_total, one, two):
    t1, t2 = one["story"], two["story"]
    ok = (one["describe"] == ["done", "described"] and one["provider_requests"] == control_total + 1 and t1["transport_retries"] == 1
          and two["describe"] == ["failed", "model_unreachable"] and two["provider_requests"] == 3 and two["kept_equal"])
    return ok, {"control_requests": control_total, "one_drop": [one["describe"], one["provider_requests"], t1["transport_retries"]],
                "two_drops": [two["describe"], two["provider_requests"], t2["transport_retries"], two["kept_equal"]]}


def check_new_event_keys(rows):
    """Every relayed new event carries all its keys (AC-6)."""
    missing = []
    for block, keys in NEW_EVENTS.items():
        for row in of(rows, block):
            if not keys <= row.keys():
                missing.append((block, sorted(keys - row.keys())))
    for row in of(rows, "SECTION_MODEL_RETRY"):
        need = ANSWER_RETRY_KEYS if row.get("reason") == "section_map_invalid" else RETRY_KEYS
        if not need <= row.keys():
            missing.append(("SECTION_MODEL_RETRY", sorted(need - row.keys())))
    return missing


def distinctive_phrases(texts, count=10):
    """Deterministic distinctive 6-word phrases spread over the fixture texts."""
    words = []
    for text in texts:
        words += re.findall(r"[\w'’-]+", text)
    step = max(1, (len(words) - 6) // count)
    return [" ".join(words[i * step:i * step + 6]) for i in range(count)]


def leaks(paths, phrases):
    """{phrase: [files]} for every phrase found, ignoring case and whitespace runs."""
    found = {}
    for path in paths:
        text = re.sub(r"\s+", " ", Path(path).read_text(errors="replace")).casefold()
        for phrase in phrases:
            if phrase.casefold() in text:
                found.setdefault(phrase, []).append(str(path))
    return found


def key_sets(rows):
    sets = {}
    for r in rows:
        if "block" in r:
            sets.setdefault(r["block"], set()).update(k for k in r if k not in ("timestamp", "child_timestamp"))
    return sets


# ---- running the product ----

def tool_process(command, env_extra=None):
    import subprocess as sp
    env = dict(os.environ)
    env.update(env_extra or {})
    process = sp.Popen(command, stdout=sp.PIPE, env=env, text=True, cwd=str(HERE))
    return process, json.loads(process.stdout.readline())["base_url"]


def start_controlled(folder, key, *options):
    command = [sys.executable, "-B", str(HERE / "speech_controlled_provider.py"), "--counts",
               str(folder / "provider-counts.jsonl"), "--key-env", "UPSTREAM_KEY", *map(str, options)]
    return tool_process(command, {"UPSTREAM_KEY": key or ""})


def stop(process):
    if process:
        process.terminate()
        process.wait(timeout=10)


def counts_of(folder, name="provider-counts.jsonl"):
    path = folder / name
    return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []


def role_model(name):
    for var in ("MEMORY_OS_TEXT_MODEL", "MEMORY_OS_SPEECH_TEXT_MODEL"):
        os.environ[var] = name


def controlled_options(mode, *extra):
    return ("--mode", mode, "--upstream", UPSTREAM, "--upstream-model", MODEL, *extra)


def describe_facts(rows, before, after, final, provider_rows, result=None):
    parsed = reader.read_speech_note(after["note"].encode()) if after["note"] else {}
    earlier = reader.read_speech_note(before["note"].encode()) if before["note"] else {}
    same = None
    if parsed and earlier:
        same = all(parsed["header"].get(k) == earlier["header"].get(k) for k in ("transcript_sha256", "timeline_sha256"))
        same = same and before["provenance"]["transcript_sha256"] == after["provenance"]["transcript_sha256"] \
            and before["provenance"]["timeline_sha256"] == after["provenance"]["timeline_sha256"]
    return {"digests_equal": same, "describe": [after["describe"], after["describe_reason"]], "rows": rows, "story": story(rows),
            "kept_equal": after["note"] == before["note"], "final": final["final"], "result": result,
            "guide_version": parsed.get("guide_version"), "recognition_rows": len(of(rows, "SPEECH_CORE_READY")),
            "provider_requests": len(provider_rows),
            "provider_discovery": len([r for r in provider_rows if r.get("shape") == "discovery"]),
            "note_sha256": after["note_sha256"], "before_sha256": before["note_sha256"]}


def run_describe(root, name, saved, source, digest, controlled=None, real=False, accept=False, seconds=35 * 60,
                 chain_factory=None):
    """One describe-only reprocess on a copy of `saved`. `controlled` is the controlled provider's options
    (forwarding to the real model unless told otherwise); `real` goes straight to the real endpoint."""
    folder = root / name
    store = t13.copy_store(saved, root, name, digest)
    key = KEY
    process = base = None
    stop_chain = None
    try:
        if chain_factory is not None:
            base, stop_chain = chain_factory(folder)
            t13.configure("controlled", digest, base)
            role_model(MODEL)
        elif controlled is not None:
            process, base = start_controlled(folder, key, *controlled)
            t13.configure("controlled", digest, base)
            role_model(MODEL)
        else:
            os.environ["OPENAI_API_KEY"] = key or ""
            t13.configure("real", digest, audit=folder / "audit")
        host = Host(folder, "host", persisted=store)
        with host.run():
            host.ready()
            before = t13.state(host, digest)
            marker = len(host.traces())
            status, reply = t13.post(host, digest, {"step": "describe", "wait_seconds": 0})
            views = []
            final = t13.wait_final(host, digest, before["epoch"], views, seconds=seconds)
            after = t13.state(host, digest)
            rows = host.traces()[marker:]
            (folder / "host-log-describe.json").write_text(json.dumps(rows, indent=1))
            (folder / "note-before.md").write_text(before["note"] or "")
            (folder / "note-after.md").write_text(after["note"] or "")
            (folder / "feed.json").write_text(json.dumps(host.feed(digest), indent=1))
            result = t13.place_again(host, source, folder, digest, "after") if accept else None
    finally:
        stop(process)
        if stop_chain:
            stop_chain()
    facts = describe_facts(rows, before, after, final, counts_of(folder), result)
    facts["request_status"] = status
    (folder / "facts.json").write_text(json.dumps({k: v for k, v in facts.items() if k != "rows"}, indent=1, default=str))
    return facts


def fresh_run(root, name, filename, data, controlled=None, replay=None, role=True, seconds=40 * 60, env=None,
              chain_factory=None):
    """One normal watched-folder run of a fictional file. `controlled`: controlled-provider options;
    `replay`: a ready (process, base_url); role=False for the base-only control."""
    folder = root / name
    folder.mkdir(mode=0o700)
    digest = sha256(data).hexdigest()
    staged = folder / filename
    staged.write_bytes(data)
    key = KEY
    process = None
    stop_chain = None
    try:
        if not role:
            t13.configure("off", digest)
        elif chain_factory is not None:
            base, stop_chain = chain_factory(folder)
            t13.configure("controlled", digest, base)
            role_model(MODEL)
        elif replay is not None:
            t13.configure("controlled", digest, replay[1])
            role_model(MODEL)
        else:
            process, base = start_controlled(folder, key, *controlled)
            t13.configure("controlled", digest, base)
            role_model(MODEL)
        os.environ.update(env or {})
        host = Host(folder, "host")
        inbox = folder / "inbox"
        inbox.mkdir()
        started = monotonic()
        with host.run():
            host.ready()
            host.watch(inbox)
            place_source(staged, inbox / filename)
            result = await_result(host, digest)
            item = host.item(digest)
            rows = host.traces()
            note = (item.get("note") or {}).get("markdown")
    finally:
        stop(process)
        if stop_chain:
            stop_chain()
        for var in (env or {}):
            os.environ.pop(var, None)
    (folder / "host-log.json").write_text(json.dumps(rows, indent=1))
    (folder / "note.md").write_text(note or "")
    provider_rows = counts_of(folder)
    return {"digest": digest, "result": result, "item": item, "rows": rows, "story": story(rows), "note": note,
            "describe": [item["stages"]["describe"]["state"], item["stages"]["describe"].get("reason")],
            "final": item["final"], "provider_requests": len(provider_rows),
            "provider_discovery": len([r for r in provider_rows if r.get("shape") == "discovery"]),
            "seconds": monotonic() - started, "provider_rows": provider_rows}


def text_fixture(copies=1):
    from semantic_text_fixtures import LONG
    body = LONG.body if copies == 1 else "\n\n".join([LONG.body] * copies)
    return ("long-notes.md", ("﻿" + body).replace("\n", "\r\n").encode())


def pdf_fixture(folder):
    from check_evidence_genres import fixtures
    work = folder / "pdf-work"
    work.mkdir()
    path = fixtures(work)["technical"]
    return path.name, path.read_bytes()


def summary_of(name, ok, detail):
    return verdict(name, ok, **detail)


def finish():
    print(json.dumps({"failed_checks": t13.FAIL}))
    return 1 if t13.FAIL else 0


# ---- criteria ----

def ac1(args, root):
    saved, wav = args.fallback_store.resolve(strict=True), args.fallback_wav.resolve(strict=True)
    digest = sha256(wav.read_bytes()).hexdigest()
    counted, unreachable, attempt = 0, 0, 0
    while counted < 3 and unreachable < 3:
        attempt += 1
        facts = run_describe(root, f"ac1-run{attempt}", saved, wav, digest, real=True)
        s = facts["story"]
        if facts["describe"] == ["failed", "model_unreachable"]:
            unreachable += 1
            verdict(f"ac1:run{attempt}", True, counted=False, outcome="model_unreachable (not counted, run again)", story=s)
            continue
        counted += 1
        ok = (facts["describe"] == ["done", "described"] and facts["recognition_rows"] == 0 and facts["guide_version"] == 2
              and facts["digests_equal"] is True and len(of(facts["rows"], "SPEECH_BASE_REUSED")) == 1)
        verdict(f"ac1:run{attempt}", ok, counted=True, describe=facts["describe"], recognition_rows=facts["recognition_rows"],
                rejected_answers=len(s["rejected"]), retries=s["answer_retries"], splits=len(s["splits"]),
                windows=s["windows"], validated=s["validated"], requests=s["discovery_requests"],
                base_reused=len(of(facts["rows"], "SPEECH_BASE_REUSED")), transcript_and_timeline_digests_equal=facts["digests_equal"])
    verdict("ac1:three_counted_runs", counted == 3, counted=counted, not_counted=unreachable,
            report="pending" if counted < 3 else "complete")


def ac2(args, root):
    saved, wav = args.fallback_store.resolve(strict=True), args.fallback_wav.resolve(strict=True)
    digest = sha256(wav.read_bytes()).hexdigest()
    plans = {
        "k1": (["--invalid-discovery-from", 5, "--invalid-discovery-count", 1], lambda f: check_k(f, 1)),
        "k2": (["--invalid-discovery-from", 5, "--invalid-discovery-count", 2], lambda f: check_k(f, 2)),
        "every": (["--invalid-discovery-from", 5, "--invalid-discovery-count", 0], check_every),
        "truncated-discovery": (["--length-discovery", 5], check_truncated_discovery),
        "truncated-final": (["--length-final", 1], check_truncated_final),
    }
    for name in [c for c in plans if not args.cases or c in args.cases]:
        options, judge = plans[name]
        facts = run_describe(root, f"ac2-{name}", saved, wav, digest, controlled=controlled_options("discovery", *options),
                             accept=name == "truncated-final")
        ok, detail = judge(facts)
        summary_of(f"ac2:{name}", ok, detail)
    for kind in [c for c in ("text", "text-k2", "pdf") if not args.cases or c in args.cases or "k1" in args.cases]:
        if kind.startswith("text"):
            filename, data = text_fixture()
            options = ["--invalid-discovery-from", 5, "--invalid-discovery-count", 2 if kind == "text-k2" else 1]
            family = "fragments"
        else:
            filename, data = pdf_fixture(root)
            options = ["--invalid-discovery-from", 1, "--invalid-discovery-count", 1, "--invalid-field", "title"]
            family = "sections"
        facts = fresh_run(root, f"ac2-{kind}", filename, data, controlled=controlled_options("discovery", *options))
        facts.update(recognition_rows=0, kept_equal=True, guide_version=None)
        window = 5 if kind.startswith("text") else 1
        starts = None
        if kind == "text-k2" and facts["note"]:
            import compact_note_reader
            starts = {f["start"] for f in compact_note_reader.read_note(facts["note"].encode())["fragments"]}
        ok, detail = check_k(facts, 2 if kind == "text-k2" else 1, window=window, family=family, note_fragment_starts=starts)
        summary_of(f"ac2:{kind}", ok, detail)


def ac3(args, root):
    name, long_text = text_fixture(copies=6)
    control = fresh_run(root, "ac3-control", name, long_text, role=False)
    for case in [c for c in ("a", "b") if not args.cases or c in args.cases]:
        if case == "a":
            filename, data = name, long_text
            options = ("--mode", "local-discovery")
        else:
            filename, data = text_fixture()
            options = ("--mode", "local-discovery", "--delay", 80)
        base_note = control["note"] if case == "a" else fresh_run(root, "ac3-control-long", filename, data, role=False)["note"]
        facts = fresh_run(root, f"ac3-{case}", filename, data, controlled=options, seconds=45 * 60)
        facts.update(kept_equal=facts["note"] == base_note, guide_version=None, provider_requests=facts["provider_requests"])
        ok, detail = check_budget(facts, deadline=case == "b")
        summary_of(f"ac3:{case}", ok, detail)


def ac5(args, root):
    saved, wav = args.meeting_store.resolve(strict=True), args.meeting_wav.resolve(strict=True)
    digest = sha256(wav.read_bytes()).hexdigest()
    runs = {}
    for name, drops in (("control", ""), ("one-drop", "2"), ("two-drops", "2,3")):
        options = ["--drop-requests", drops] if drops else []
        runs[name] = run_describe(root, f"ac5-{name}", saved, wav, digest, controlled=controlled_options("discovery", *options))
    ok, detail = check_drops(runs["control"]["provider_requests"], runs["one-drop"], runs["two-drops"])
    summary_of("ac5:drops", ok, {"control_describe": runs["control"]["describe"], **detail})


def source_tree_digest(old_src):
    """sha256 of the sorted listing `FILE_SHA256  RELATIVE_PATH` over every file under the tree."""
    listing = "".join(f"{sha256((old_src / p).read_bytes()).hexdigest()}  {p.as_posix()}\n"
                      for p in sorted(q.relative_to(old_src) for q in old_src.rglob("*") if q.is_file()))
    return sha256(listing.encode()).hexdigest()


def old_code_check(old_src, expected):
    return source_tree_digest(old_src) == expected


def ac4(args, root):
    """Record with the old code, replay to the new code; four sources. Recordings go to --replay-dir."""
    old_src = args.old_source.resolve(strict=True)
    actual = source_tree_digest(old_src)
    verdict("ac4:old_source_digest", actual == args.old_digest, digest_of_the_tree_used=actual,
            files=len([q for q in old_src.rglob("*") if q.is_file()]), expected=args.old_digest)
    imported = subprocess.run([str(HERE.parent / ".venv/bin/python"), "-B", "-c", "import memory_os;print(memory_os.__file__)"],
                              env={**os.environ, "PYTHONPATH": str(old_src)}, capture_output=True, text=True)
    verdict("ac4:old_source_is_what_runs", imported.stdout.strip().startswith(str(old_src)), imported_from_old_copy=
            imported.stdout.strip().startswith(str(old_src)))
    replay_dir = args.replay_dir.resolve()
    replay_dir.mkdir(parents=True, exist_ok=True)
    from text_watch_fixtures import sources
    items = [("text-" + Path(n).stem.lower(), n, raw) for n, (raw, *_) in sources().items()]
    items.append(("pdf-technical",) + pdf_fixture(root))
    meeting = args.meeting_wav.resolve(strict=True)
    items.append(("meeting-speech", meeting.name, meeting.read_bytes()))
    key = KEY
    for tag, filename, data in items:
        recording = replay_dir / f"t021-{tag}.jsonl"
        if recording.exists():
            verdict(f"ac4:{tag}", False, reason="recording exists; a new capture would repeat occurrences")
            continue
        phases = {}
        for phase in ("record", "replay"):
            folder = root / f"ac4-{tag}-{phase}-provider"
            folder.mkdir()
            command = [sys.executable, "-B", str(HERE / "replay_provider.py")]
            command += ["record", UPSTREAM, str(recording)] if phase == "record" else ["replay", str(recording)]
            command += ["--counts", str(folder / "counts.json"), "--key-env", "UPSTREAM_KEY"]
            process = tool_process(command, {"UPSTREAM_KEY": key or ""})
            try:
                env = {"PYTHONPATH": str(old_src)} if phase == "record" else None
                phases[phase] = fresh_run(root, f"ac4-{tag}-{phase}", filename, data, replay=process, env=env, seconds=40 * 60)
            finally:
                stop(process[0])
            phases[phase]["counts"] = json.loads((folder / "counts.json").read_text())
        rec, rep = phases["record"], phases["replay"]
        recorded = len(recording.read_text().splitlines())
        rec_keys, rep_keys = key_sets(rec["rows"]), key_sets(rep["rows"])
        extra = {b: sorted(rep_keys[b] - rec_keys.get(b, set())) for b in rep_keys if rep_keys[b] - rec_keys.get(b, set())}
        retries = len(of(rep["rows"], "SECTION_MODEL_RETRY")) + len(of(rep["rows"], "SECTION_WINDOW_SPLIT"))
        ok = (rep["counts"]["unknown"] == 0 and rep["counts"]["served"] == recorded == rec["counts"]["recorded"]
              and rec["item"]["note"]["sha256"] == rep["item"]["note"]["sha256"] and not retries)
        verdict(f"ac4:{tag}", ok, recorded_requests=recorded, replay_unknown=rep["counts"]["unknown"],
                replay_served=rep["counts"]["served"], note_equal=rec["item"]["note"]["sha256"] == rep["item"]["note"]["sha256"],
                record_describe=rec["describe"], replay_describe=rep["describe"], keys_only_in_replay=extra,
                retries_or_splits=retries)


def ac6(args, root):
    rows = []
    saved = sorted(args.logs_root.rglob("host-log*.json"))
    for path in saved:
        rows += json.loads(path.read_text())
    if not saved:
        for path in sorted(args.logs_root.rglob("host/stderr")):
            rows += [json.loads(l) for l in path.read_text().splitlines() if l.startswith("{") and '"block"' in l]
    s = story(rows)
    missing = check_new_event_keys(rows)
    verdict("ac6:new_events_relayed_with_all_keys", bool(rows) and not missing and bool(s["rejected"] or s["splits"]),
            missing=missing[:10], events={b: len(of(rows, b)) for b in (*NEW_EVENTS, "SECTION_MODEL_RETRY")})
    texts = [text_fixture()[1].decode("utf-8-sig")]
    if args.phrase_files:
        texts += [p.read_text() for p in args.phrase_files]
    phrases = distinctive_phrases(texts)
    # logs only: host and service stderr/stdout, the saved host log rows, provider counts, the child trace and the
    # runs' own console output. Not the host's result events (`driver.jsonl`), `facts.json` or the notes: those hold the note.
    paths = [p for p in args.logs_root.rglob("*") if p.is_file() and "blobs" not in p.parts and "inbox" not in p.parts
             and (p.name in ("stderr", "stdout", "child.jsonl") or p.name.startswith(("host-log", "provider-counts"))
                  or p.suffix in (".out", ".err", ".log")) and p.stat().st_size < 200_000_000]
    found = leaks(paths, phrases)
    verdict("ac6:no_fixture_phrase_in_any_log", not found, phrases=len(phrases), files_searched=len(paths),
            found={k: v[:3] for k, v in found.items()})
    sample = subprocess.run([str(HERE.parent / ".venv/bin/python"), "-m", "pytest", "-q", "tests/test_speech_trace_sample.py"],
                            cwd=str(HERE.parent), capture_output=True, text=True)
    host = subprocess.run(["pnpm", "exec", "vitest", "run", "src/Pipeline.test.ts"], cwd=str(HERE.parents[2] / "apps/server"),
                          capture_output=True, text=True)
    verdict("ac6:shared_sample_tests", sample.returncode == 0 and host.returncode == 0,
            module=sample.stdout.strip().splitlines()[-1:] , host=host.stdout.strip().splitlines()[-4:])
    print(json.dumps({"account_from_log_alone": {k: s[k] for k in ("windows", "discovery_requests", "requests_per_window",
                                                                   "rejected", "splits", "answer_retries", "transport_retries",
                                                                   "failures", "describe")}}, default=str))
    print("Write the account by hand from the line above, then compare with the feed and SQLite of each run (facts.json).")


def ac7(args, root):
    results = []
    for test in args.module_tests:
        run = subprocess.run([str(HERE.parent / ".venv/bin/python"), "-m", "pytest", "-q", str(test)], cwd=str(HERE.parent),
                             capture_output=True, text=True)
        results.append((str(test), run.returncode, run.stdout.strip().splitlines()[-1:]))
    verdict("ac7:module_tests", bool(results) and all(r[1] == 0 for r in results), runs=results)
    live = subprocess.run([sys.executable, "-B", str(HERE / "check_t021_transport.py"), "--count", str(args.count)],
                          capture_output=True, text=True, cwd=str(HERE))
    last = live.stdout.strip().splitlines()[-1:] or [""]
    try:
        counts = json.loads(last[0])
    except ValueError:
        counts = {}
    ok = (live.returncode == 0 and counts.get("answers") == args.count and counts.get("signal_alarm") == 0
          and counts.get("exit_error") == 0 and counts.get("unreachable_without_transport_error", 0) == 0)
    verdict("ac7:live_300", ok, counts=counts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path)
    parser.add_argument("criterion", choices=("ac1", "ac2", "ac3", "ac4", "ac5", "ac6", "ac7"))
    parser.add_argument("--fallback-store", type=Path)
    parser.add_argument("--fallback-wav", type=Path)
    parser.add_argument("--meeting-store", type=Path)
    parser.add_argument("--meeting-wav", type=Path)
    parser.add_argument("--old-source", type=Path)
    parser.add_argument("--old-digest", default="aa717905cd730d3470e6a432cf1dfd873c14b8a856ded99eea18e243933ac6d3")
    parser.add_argument("--replay-dir", type=Path)
    parser.add_argument("--logs-root", type=Path)
    parser.add_argument("--phrase-files", type=Path, nargs="*")
    parser.add_argument("--module-tests", type=Path, nargs="*", default=[])
    parser.add_argument("--count", type=int, default=300)
    parser.add_argument("--cases", nargs="*")
    args = parser.parse_args(argv)
    os.umask(0o077)
    root = args.root.resolve()
    root.mkdir(mode=0o700, exist_ok=True)
    globals()[args.criterion](args, root)
    return finish()


if __name__ == "__main__":
    sys.exit(main())
