"""SPEC-018 (T-023) acceptance through the running host: AC-1, AC-2, AC-3 (service part), AC-4, AC-5 (b), AC-6, AC-7 (log part).

Real host (`pnpm start`) and module service over a disposable store; a fictional file placed in a watched folder; the
controlled provider (`speech_controlled_provider.py`) forwards to the real model, the replay provider
(`replay_provider.py`) records and replays. Builds on `check_t021_criteria.py`. Prints counts and verdicts only.

    python scenarios/check_t023_host.py ROOT FIXTURE_DIR ac1|ac2|ac3|ac4|ac6
    python scenarios/check_t023_host.py ROOT FIXTURE_DIR ac5b --old-src DIR --old-digest HEX --replay-dir DIR
    python scenarios/check_t023_host.py ROOT FIXTURE_DIR ac7 --logs-root DIR

OPENAI_API_KEY must be in THIS process (only the provider processes receive it; it is never printed or written).
ROOT and the recordings belong outside the repository.
"""
import argparse
import json
import re
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_t021_criteria as c  # noqa: E402
import compact_note_reader as reader  # noqa: E402

PARAGRAPH_KEYS = {"phase", "stream_start", "characters", "lines", "line_cuts", "line_candidates"}
UNCUT_KEYS = {"phase", "stream_start", "cap", "cause", "block_type"}
CHAT_START = b"["
KIND = {"fence": "fence", "list": "bullet_list", "quote": "blockquote", "table": "table", "html": "html_block"}


def fixture(fixtures, name):
    path = Path(fixtures) / f"{name}.txt"
    return path.name, path.read_bytes()


def run(root, fixtures, name, label=None, controlled=("passthrough",), role=True, env=None):
    filename, data = fixture(fixtures, name)
    options = c.controlled_options(*controlled) if role else None
    return c.fresh_run(root, label or name, filename, data, controlled=options, role=role, env=env), data


def prepared(rows):
    return c.of(rows, "SECTION_WINDOW_PREPARED", phase="discovery")


def whole_windows(rows):
    """The first-size windows (a part of a split carries `part`)."""
    return [r for r in prepared(rows) if "part" not in r]


def account(rows):
    """What the log alone says about a native-text description (AC-7)."""
    paragraphs = c.of(rows, "SECTION_PARAGRAPH_LINES")
    windows = whole_windows(rows)
    return {
        "paragraphs": [{k: p.get(k) for k in ("stream_start", "characters", "lines", "line_cuts", "line_candidates")} for p in paragraphs],
        "windows": [(w["window"], w["stream_start"], w["stream_end"], w["candidates"], w.get("line_candidates", 0)) for w in windows],
        "requests": len(c.discovery_requests(rows)),
        "uncut": [{k: u.get(k) for k in ("stream_start", "cap", "cause", "block_type", "longest_line")} for u in c.of(rows, "SECTION_WINDOW_UNCUT")],
        "failed": [{k: f.get(k) for k in ("reason", "phase")} for f in c.of(rows, "DESCRIPTION_FAILED")],
        "outcome": [(r.get("outcome"), r.get("reason")) for r in c.of(rows, "RESULT_COMMITTED", step="describe")],
    }


def tiles(rows, size):
    windows = whole_windows(rows)
    return (bool(windows) and windows[0]["stream_start"] == 0 and windows[-1]["stream_end"] == size
            and all(a["stream_end"] == b["stream_start"] for a, b in zip(windows, windows[1:])))


def note_facts(note, raw):
    """The offline reader on the exported note bytes: source recovered, fragments contiguous, starts at line starts, links."""
    decoded = reader.read_note(note.encode())
    fragments = decoded["fragments"]
    contiguous = (fragments[0]["start"] == 0 and fragments[-1]["end"] == len(raw)
                  and all(a["end"] == b["start"] for a, b in zip(fragments, fragments[1:])))
    starts = [f["start"] for f in fragments[1:]]
    at_line_start = all(raw[s - 1:s] == b"\n" for s in starts)
    at_chat_line = all(raw[s - 1:s] == b"\n" and raw[s:s + 1] == CHAT_START for s in starts)
    links = re.findall(r"\]\(#([^)]*)\)", note)
    anchors = set(re.findall(r'<a id="([^"]*)"></a>', note))
    return {"source_equal": decoded["source"] == raw, "fragments": len(fragments), "contiguous": contiguous,
            "starts_at_line_start": at_line_start, "starts_at_chat_line": at_chat_line,
            "links": len(links), "links_resolve": set(links) <= anchors and bool(links),
            "link_fragments": sorted({int(i.rsplit("-f", 1)[1]) for i in links if "-f" in i}),
            "fragment_ranges": [(f["start"], f["end"]) for f in fragments]}


def windows_reached(rows, facts):
    """How many of the discovery windows hold a fragment that a Contents link reaches."""
    ranges = facts["fragment_ranges"]
    reached = set()
    for number in facts["link_fragments"]:
        start = ranges[number - 1][0]
        for w in whole_windows(rows):
            if w["stream_start"] <= start < w["stream_end"]:
                reached.add(w["window"])
    return len(reached)


def relayed_keys(rows):
    problems = []
    for p in c.of(rows, "SECTION_PARAGRAPH_LINES"):
        if not PARAGRAPH_KEYS <= p.keys():
            problems.append(("SECTION_PARAGRAPH_LINES", sorted(PARAGRAPH_KEYS - p.keys())))
    for u in c.of(rows, "SECTION_WINDOW_UNCUT"):
        need = UNCUT_KEYS | ({"longest_line"} if u.get("cause") == "long_line" else set())
        if not need <= u.keys():
            problems.append(("SECTION_WINDOW_UNCUT", sorted(need - u.keys())))
    return problems


def describe_first_to_window(rows):
    """Seconds from the describe step's first event to the first SECTION_WINDOW_PREPARED, by the host log's timestamps."""
    first = next((r for r in rows if r.get("function") == "describe" and r.get("block") == "START_COMMITTED"), None)
    window = next((r for r in rows if r.get("block") == "SECTION_WINDOW_PREPARED"), None)
    if not first or not window:
        return None
    from datetime import datetime
    parse = lambda t: datetime.fromisoformat(t.replace("Z", "+00:00"))  # noqa: E731
    return (parse(window["timestamp"]) - parse(first["timestamp"])).total_seconds()


def tag(facts):
    s = facts["story"]
    return {"describe": facts["describe"], "provider_requests": facts["provider_requests"],
            "discovery_requests": s["discovery_requests"], "retries": s["answer_retries"], "splits": len(s["splits"]),
            "seconds": round(facts["seconds"], 1)}


def describe_run(rows_facts, data, expected_windows=None, chat=False):
    facts = rows_facts
    rows, note = facts["rows"], facts["note"] or ""
    window_rows = whole_windows(rows)
    out = {"account": account(rows)}
    ok = facts["describe"] == ["done", "described"]
    if ok:
        n = note_facts(note, data)
        out["note"] = {k: v for k, v in n.items() if k != "fragment_ranges"}
        ok = (n["source_equal"] and n["contiguous"] and tiles(rows, len(data.decode())) and
              (n["starts_at_chat_line"] if chat else n["starts_at_line_start"]) and n["links_resolve"])
        out["windows_with_a_linked_fragment"] = windows_reached(rows, n)
        out["windows_tile_the_stream"] = tiles(rows, len(data.decode()))
        if expected_windows is not None:
            ok = ok and len(window_rows) == expected_windows and n["fragments"] >= expected_windows
    return ok, out


def ac1(root, fixtures):
    facts, data = run(root, fixtures, "chat", "ac1-chat")
    ok, out = describe_run(facts, data, expected_windows=6, chat=True)
    para = out["account"]["paragraphs"]
    trace_ok = (len(para) == 1 and para[0]["line_cuts"] == para[0]["lines"] - 1 and 194 <= para[0]["line_candidates"] <= 244
                and len(prepared(facts["rows"])) == 6 and all("line_candidates" in r for r in prepared(facts["rows"]))
                and c.of(facts["rows"], "SECTION_WINDOW_UNCUT") == []
                and out["account"]["outcome"] == [("done", "described")] and not relayed_keys(facts["rows"]))
    ok = ok and trace_ok and out.get("windows_with_a_linked_fragment", 0) >= 3
    c.verdict("ac1:chat", ok, **tag(facts), **out, trace_ok=trace_ok, first_window_after_describe_start_s=describe_first_to_window(facts["rows"]))


def ac2(root, fixtures):
    for name, expected in (("log", 3), ("table", 3), ("edge", 2)):
        facts, data = run(root, fixtures, f"ac2-{name}" if False else name, f"ac2-{name}")
        ok, out = describe_run(facts, data, expected_windows=expected)
        out["trace"] = {"paragraph_events": len(c.of(facts["rows"], "SECTION_PARAGRAPH_LINES")),
                        "uncut": len(c.of(facts["rows"], "SECTION_WINDOW_UNCUT"))}
        ok = ok and out["trace"]["paragraph_events"] == 1 and out["trace"]["uncut"] == 0
        c.verdict(f"ac2:{name}", ok, **tag(facts), **out)


def md_counts(text):
    from check_t023_cuts import counts_of, md
    counts = counts_of(md().render(text))
    counts.pop("a")
    return counts


def ac3(root, fixtures):
    facts, data = run(root, fixtures, "mixed", "ac3-mixed")
    ok, out = describe_run(facts, data, chat=False)
    note = facts["note"] or ""
    first = re.search(r"<!--mdfy-[^>]*-open-f1-->", note)
    last = list(re.finditer(r"<!--mdfy-[^>]*-close-f\d+-->", note))[-1]
    region = note[first.start():last.end()] if first else ""
    source_counts, note_counts = md_counts(data.decode()), md_counts(region)
    cuts = out["account"]["windows"]
    code_one = bool(re.search(r"<code>[^<]*code starts here[^<]*code goes on[^<]*code ends[^<]*</code>", __import__("markdown_it").MarkdownIt("commonmark").render(region), re.S))
    em_one = bool(re.search(r"<em>[^<]*emphasis begins here[^<]*emphasis ends[^<]*</em>", __import__("markdown_it").MarkdownIt("commonmark").render(region), re.S))
    c.verdict("ac3:mixed-through-the-service", ok and source_counts == note_counts and code_one and em_one, **tag(facts), **out,
              element_counts_source=source_counts, element_counts_note_fragments=note_counts, code_span_is_one_element=code_one,
              emphasis_is_one_element=em_one)
    for name in ("fence", "list", "quote", "table", "html"):
        label = f"protected-{name}"
        facts, data = run(root, fixtures, label, f"ac3-{label}")
        base = c.fresh_run(root, f"ac3-{label}-base", f"{label}.txt", data, role=False)
        acct = account(facts["rows"])
        order = [r["block"] for r in facts["rows"] if r["block"] in ("SECTION_WINDOW_UNCUT", "DESCRIPTION_FAILED")]
        uncut = acct["uncut"]
        ok = (facts["describe"] == ["failed", "section_map_limit"] and facts["provider_requests"] == 0
              and len(uncut) == 1 and uncut[0]["cause"] == "protected_block" and uncut[0]["block_type"] == KIND[name] and order == ["SECTION_WINDOW_UNCUT", "DESCRIPTION_FAILED"]
              and not prepared(facts["rows"]) and (facts["note"] or "") == (base["note"] or "") and not relayed_keys(facts["rows"]))
        c.verdict(f"ac3:{label}", ok, **tag(facts), uncut=uncut, event_order=order, note_equals_base=(facts["note"] or "") == (base["note"] or ""),
                  prepared_windows=len(prepared(facts["rows"])))


def ac4(root, fixtures):
    for name, cause in (("long-line", "long_line"), ("uncuttable", "no_neutral_cut")):
        facts, data = run(root, fixtures, name, f"ac4-{name}")
        base = c.fresh_run(root, f"ac4-{name}-base", f"{name}.txt", data, role=False)
        acct = account(facts["rows"])
        uncut = acct["uncut"]
        order = [r["block"] for r in facts["rows"] if r["block"] in ("SECTION_WINDOW_UNCUT", "DESCRIPTION_FAILED")]
        extra = {"longest_line": 70_000} if cause == "long_line" else {}
        ok = (facts["describe"] == ["failed", "section_map_limit"] and facts["provider_requests"] == 0 and len(uncut) == 1
              and uncut[0]["cause"] == cause and uncut[0]["block_type"] == "paragraph" and all(uncut[0].get(k) == v for k, v in extra.items())
              and order == ["SECTION_WINDOW_UNCUT", "DESCRIPTION_FAILED"] and not prepared(facts["rows"])
              and (facts["note"] or "") == (base["note"] or "") and not relayed_keys(facts["rows"]))
        c.verdict(f"ac4:{name}", ok, **tag(facts), uncut=uncut, event_order=order, note_equals_base=(facts["note"] or "") == (base["note"] or ""),
                  note_sha256=sha256((facts["note"] or "").encode()).hexdigest()[:16])


def ac6(root, fixtures):
    options = ("discovery", "--invalid-discovery-from", 3, "--invalid-discovery-count", 2)
    facts, data = run(root, fixtures, "chat", "ac6-chat", controlled=options)
    ok, out = describe_run(facts, data, chat=True)
    rows, s = facts["rows"], facts["story"]
    windows = len(whole_windows(rows))
    splits = c.of(rows, "SECTION_WINDOW_SPLIT", window=3)
    parts = {p: c.of(rows, "SECTION_WINDOW_PREPARED", window=3, part=p) for p in (1, 2)}
    part2 = parts[2][0]["stream_start"] if parts[2] else None
    part_ok = (len(splits) == 1 and all(len(v) == 1 for v in parts.values()) and part2 is not None
               and data[part2 - 1:part2] == b"\n" and data[part2:part2 + 1] == CHAT_START
               and parts[1][0]["stream_end"] == part2)
    detail = {"windows": windows, "provider_discovery": facts["provider_discovery"],
              "split_events": s["splits"], "part_prepared": {p: [{k: r.get(k) for k in ("stream_start", "stream_end", "candidates", "line_candidates", "part")} for r in v] for p, v in parts.items()},
              "part2_start": part2}
    ok = ok and part_ok and s["discovery_requests"] == windows + 3 == 9 and facts["provider_discovery"] == 9
    c.verdict("ac6:split-at-a-line-candidate", ok, **tag(facts), **out, **detail)


def ac5b(root, fixtures, args):
    old_src = args.old_src.resolve(strict=True)
    actual = c.source_tree_digest(old_src)
    c.verdict("ac5b:old_source_digest", actual == args.old_digest, digest=actual, files=len([q for q in old_src.rglob("*") if q.is_file()]))
    imported = subprocess.run([str(HERE.parent / ".venv/bin/python"), "-B", "-c", "import memory_os;print(memory_os.__file__)"],
                              env={**__import__("os").environ, "PYTHONPATH": str(old_src)}, capture_output=True, text=True)
    c.verdict("ac5b:old_source_is_what_imports", imported.stdout.strip().startswith(str(old_src)))
    # canary: the old code run by the service fails the chat; the new code does not (proves PYTHONPATH reaches the service)
    old_chat, _ = run(root, fixtures, "chat", "ac5b-canary-old-chat", env={"PYTHONPATH": str(old_src)})
    c.verdict("ac5b:canary_old_service_refuses_the_chat", old_chat["describe"] == ["failed", "section_map_limit"]
              and old_chat["provider_requests"] == 0 and not c.of(old_chat["rows"], "SECTION_PARAGRAPH_LINES"), **tag(old_chat))
    replay_dir = args.replay_dir.resolve()
    replay_dir.mkdir(parents=True, exist_ok=True)
    from text_watch_fixtures import sources
    items = [("text-" + Path(n).stem.lower(), n, raw) for n, (raw, *_) in sources().items()]
    items.append(("pdf-technical",) + c.pdf_fixture(root))
    for label, filename, data in items:
        recording = replay_dir / f"t023-{label}.jsonl"
        if recording.exists():
            c.verdict(f"ac5b:{label}", False, reason="recording exists")
            continue
        phases = {}
        for phase in ("record", "replay"):
            folder = root / f"ac5b-{label}-{phase}-provider"
            folder.mkdir()
            command = [sys.executable, "-B", str(HERE / "replay_provider.py")]
            command += ["record", c.UPSTREAM, str(recording)] if phase == "record" else ["replay", str(recording)]
            command += ["--counts", str(folder / "counts.json"), "--key-env", "UPSTREAM_KEY"]
            process = c.tool_process(command, {"UPSTREAM_KEY": c.KEY or ""})
            try:
                env = {"PYTHONPATH": str(old_src)} if phase == "record" else None
                phases[phase] = c.fresh_run(root, f"ac5b-{label}-{phase}", filename, data, replay=process, env=env, seconds=40 * 60)
            finally:
                c.stop(process[0])
            phases[phase]["counts"] = json.loads((folder / "counts.json").read_text())
        rec, rep = phases["record"], phases["replay"]
        recorded = len(recording.read_text().splitlines())
        retries = len(c.of(rep["rows"], "SECTION_MODEL_RETRY")) + len(c.of(rep["rows"], "SECTION_WINDOW_SPLIT"))
        new_events = {b: len(c.of(rep["rows"], b)) for b in ("SECTION_PARAGRAPH_LINES", "SECTION_WINDOW_UNCUT")}
        rec_keys, rep_keys = c.key_sets(rec["rows"]), c.key_sets(rep["rows"])
        extra = {b: sorted(rep_keys[b] - rec_keys.get(b, set())) for b in rep_keys if rep_keys[b] - rec_keys.get(b, set())}
        ok = (rep["counts"]["unknown"] == 0 and rep["counts"]["served"] == recorded == rec["counts"]["recorded"]
              and rec["item"]["note"]["sha256"] == rep["item"]["note"]["sha256"] and not retries
              and rec["describe"] == rep["describe"] == ["done", "described"] and not any(new_events.values()))
        c.verdict(f"ac5b:{label}", ok, recorded_requests=recorded, replay_unknown=rep["counts"]["unknown"], replay_served=rep["counts"]["served"],
                  note_sha256_old=rec["item"]["note"]["sha256"], note_sha256_new=rep["item"]["note"]["sha256"],
                  record_describe=rec["describe"], replay_describe=rep["describe"], new_events_in_replay=new_events,
                  keys_only_in_replay=extra, retries_or_splits=retries)


def ac7(root, fixtures, args):
    logs = Path(args.logs_root)
    rows = []
    folders = sorted(p.parent for p in logs.rglob("host-log.json"))
    missing = []
    for path in sorted(logs.rglob("host-log.json")):
        part = json.loads(path.read_text())
        rows += part
        missing += relayed_keys(part)
    c.verdict("ac7:relayed_with_all_keys", bool(rows) and not missing, runs=len(folders), missing=missing[:10],
              events={b: len(c.of(rows, b)) for b in ("SECTION_PARAGRAPH_LINES", "SECTION_WINDOW_UNCUT", "SECTION_WINDOW_PREPARED")})
    uncut_like = [r for r in rows if "cause" in r and "cap" in r and "stream_start" in r]
    named = [r for r in uncut_like if r.get("block") == "SECTION_WINDOW_UNCUT"]
    c.verdict("ac7:host_names_the_uncut_event", bool(uncut_like) and len(named) == len(uncut_like), uncut_like_rows=len(uncut_like), named_as_spec=len(named),
              names_seen=sorted({r.get("block") for r in uncut_like}), block_types=sorted({r.get("block_type") for r in uncut_like}))
    # the account of each run from its host log alone, set against the stored note and the provider's counts
    for folder in folders:
        part = json.loads((folder / "host-log.json").read_text())
        acct = account(part)
        note_path = folder / "note.md"
        notes = note_path.read_text() if note_path.exists() else ""
        provider = c.counts_of(folder)
        fragments = len(re.findall(r"<!--mdfy-[^>]*-open-f\d+-->", notes))
        c.verdict(f"ac7:account:{folder.name}", True, windows=len(acct["windows"]), paragraphs=acct["paragraphs"], log_requests=acct["requests"],
                  provider_discovery=len([r for r in provider if r.get("shape") == "discovery"]), fragments_in_note=fragments,
                  outcome=acct["outcome"], failed=acct["failed"], uncut_events_named_as_spec=len(acct["uncut"]))
    texts = [Path(fixtures, f"{n}.txt").read_text() for n in ("chat", "log", "table", "mixed", "long-line", "uncuttable")]
    phrases = c.distinctive_phrases(texts)
    paths = [p for p in logs.rglob("*") if p.is_file() and "blobs" not in p.parts and "inbox" not in p.parts and "store" not in p.parts
             and (p.name in ("stderr", "stdout", "child.jsonl") or p.name.startswith(("host-log", "provider-counts")) or p.suffix in (".out", ".err", ".log"))
             and p.stat().st_size < 200_000_000]
    found = c.leaks(paths, phrases)
    c.verdict("ac7:no_fixture_phrase_in_any_log", not found, phrases=len(phrases), files_searched=len(paths), found={k: v[:3] for k, v in found.items()})
    sample = subprocess.run([str(HERE.parent / ".venv/bin/python"), "-m", "pytest", "-q", "tests/test_speech_trace_sample.py"],
                            cwd=str(HERE.parent), capture_output=True, text=True)
    c.verdict("ac7:shared_sample_tests", sample.returncode == 0, tail=sample.stdout.strip().splitlines()[-1:])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path)
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("criterion", choices=("ac1", "ac2", "ac3", "ac4", "ac5b", "ac6", "ac7"))
    parser.add_argument("--old-src", type=Path)
    parser.add_argument("--old-digest")
    parser.add_argument("--replay-dir", type=Path)
    parser.add_argument("--logs-root", type=Path)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    root.mkdir(mode=0o700, exist_ok=True)
    fn = {"ac1": ac1, "ac2": ac2, "ac3": ac3, "ac4": ac4, "ac6": ac6}.get(args.criterion)
    if fn:
        fn(root, args.fixtures)
    elif args.criterion == "ac5b":
        ac5b(root, args.fixtures, args)
    else:
        ac7(root, args.fixtures, args)
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
