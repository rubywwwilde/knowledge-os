"""SPEC-018 (T-023) acceptance, the model-free parts: windows and candidates of native text, AC-3, AC-5 (a), AC-7 timing.

Run it with the module's Python. `dump` lists the windows of files with whichever `memory_os` the process imports, so
the old code is run by putting the reference copy's `src` first on PYTHONPATH.

    python scenarios/check_t023_cuts.py dump OUT.json FILE [FILE ...]
    python scenarios/check_t023_cuts.py ac3 FIXTURE_DIR OUT_DIR
    python scenarios/check_t023_cuts.py ac5a OLD_SRC OUT_DIR FILE [FILE ...]
    python scenarios/check_t023_cuts.py ac7 FIXTURE_DIR

Fictional or invented files only. Prints counts, positions and verdicts; never a file's text.
"""
import json
import os
import random
import subprocess
import sys
import time
from bisect import bisect_right
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
FAIL = []


def verdict(name, ok, **fields):
    if not ok:
        FAIL.append(name)
    print(json.dumps({"check": name, "verdict": "pass" if ok else "FAIL", **fields}, default=str), flush=True)
    return ok


def body_of(path):
    from memory_os.converters.text import normalize_text
    return normalize_text(Path(path).read_bytes())


def source_of(body):
    from memory_os.section_windows import SectionSource
    raw = body.encode()
    return SectionSource(body, [{"start_byte": 0, "end_byte": len(raw), "eligible": True}], paginated=False)


def listing(path):
    body = body_of(path)
    source = source_of(body)
    started = time.perf_counter()
    try:
        windows = [(w.start, w.end, list(w.positions)) for w in source.windows()]
        error = None
    except Exception as exc:  # noqa: BLE001 - report the class and reason of whatever the cutter raised
        windows, error = [], {"class": type(exc).__name__, "reason": getattr(exc, "reason", None),
                              "uncut": getattr(exc, "uncut", None)}
    return {"characters": len(body), "seconds": round(time.perf_counter() - started, 3), "windows": windows,
            "error": error, "paragraph_lines": getattr(source, "paragraph_lines", None)}


def dump(out, files):
    import memory_os
    result = {"memory_os": str(Path(memory_os.__file__).parent), "files": {Path(f).name: listing(f) for f in files}}
    Path(out).write_text(json.dumps(result))
    for name, row in result["files"].items():
        print(name, row["characters"], len(row["windows"]), row["error"])


# ---- AC-3 ----

def md():
    from markdown_it import MarkdownIt
    return MarkdownIt("commonmark").enable("table")


def literal_head_tail(parser, text, cut):
    """The Verifier's own test: the head and the tail of the paragraph at `cut`, each parsed alone, join to the whole's HTML
    apart from the break between them (softbreak or hardbreak) and whitespace at the end of a text before it."""
    whole = parser.render(text)
    head, tail = parser.render(text[:cut]), parser.render(text[cut:])
    if not (head.startswith("<p>") and head.endswith("</p>\n") and tail.startswith("<p>") and tail.endswith("</p>\n")):
        return False
    if head.count("<p>") != 1 or tail.count("<p>") != 1:
        return False
    for separator in ("\n", "<br />\n"):
        if whole == head[:-5].rstrip(" ") + separator + tail[3:] or whole == head[:-5] + separator + tail[3:]:
            return True
    return False


def line_numbers(body):
    starts = [0]
    for line in body.split("\n")[:-1]:
        starts.append(starts[-1] + len(line) + 1)
    return starts


def counts_of(html):
    return {tag: html.count(f"<{tag}>") + html.count(f"<{tag} ") for tag in
            ("code", "em", "strong", "pre", "ul", "ol", "li", "blockquote", "table", "a")}


def ac3(fixtures, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    parser = md()
    path = Path(fixtures) / "mixed.txt"
    body = body_of(path)
    source = source_of(body)
    started = time.perf_counter()
    windows = list(source.windows())
    seconds = time.perf_counter() - started
    starts = line_numbers(body)
    lines = body.split("\n")
    position_of_line = {number: starts[number] for number in range(len(starts))}
    positions = sorted({p for w in windows for p in w.positions} | {w.end for w in windows} | {w.start for w in windows})
    internal = [p for p in positions if 0 < p < len(body)]
    forbidden_lines = {"code span": [401, 402], "emphasis": [901], "indented": [1400], "definition": [1800], "ordered item": [2200]}
    forbidden = {kind: [position_of_line[n] for n in numbers] for kind, numbers in forbidden_lines.items()}
    hit = {kind: [p for p in internal if p in set(spots)] for kind, spots in forbidden.items()}
    # the fixture's marker lines are where the generator says (a text check of the Verifier, not of the product)
    shapes = {"401 has code": "code goes on" in lines[401], "402 closes": lines[402].count("`") == 1,
              "901 has emphasis": "emphasis ends*" in lines[901], "1400 indented": lines[1400].startswith("    "),
              "1800 def": lines[1800] == "[label]: /target", "2200 item": lines[2200] == "2. item"}
    on_line_start = all(p in set(starts) for p in internal)
    candidates = sorted({p for w in windows for p in w.positions if 0 < p})
    started = time.perf_counter()
    failures = [p for p in candidates if not literal_head_tail(parser, body, p)]
    literal_seconds = time.perf_counter() - started
    verdict("ac3:mixed-listing", not any(hit.values()) and all(shapes.values()) and on_line_start,
            windows=len(windows), candidates=len(candidates), internal_boundaries=len(internal), at_forbidden_lines=hit,
            fixture_shapes=shapes, all_on_line_starts=on_line_start, list_seconds=round(seconds, 3),
            paragraph_lines=source.paragraph_lines)
    verdict("ac3:mixed-literal-head-tail", not failures, tested=len(candidates), failures=len(failures),
            first_failures=failures[:5], seconds=round(literal_seconds, 1))
    # negative control of my own test: it must reject the forbidden lines
    control = {kind: [literal_head_tail(parser, body, p) for p in spots] for kind, spots in forbidden.items()}
    verdict("ac3:literal-test-rejects-forbidden-lines", not any(any(v) for v in control.values()), control=control)
    (out / "mixed-windows.json").write_text(json.dumps([(w.start, w.end, list(w.positions)) for w in windows]))
    protected = {}
    for name in ("fence", "list", "quote", "table", "html"):
        file = Path(fixtures) / f"protected-{name}.txt"
        item = listing(file)
        error = item["error"] or {}
        protected[name] = {"windows": len(item["windows"]), "error": error.get("reason"), "uncut": error.get("uncut")}
    verdict("ac3:protected-listing", all(v["windows"] == 0 and v["error"] == "section_map_limit"
                                         and v["uncut"] and v["uncut"]["cause"] == "protected_block" for v in protected.values()),
            protected=protected)


# ---- AC-5 (a) ----

def ac5a(old_src, out, files):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    old_env = dict(os.environ, PYTHONPATH=str(old_src))
    new_env = dict(os.environ, PYTHONPATH="")
    new_env.pop("PYTHONPATH")
    results = {}
    for label, env in (("old", old_env), ("new", new_env)):
        target = out / f"windows-{label}.json"
        subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "dump", str(target), *map(str, files)],
                       check=True, env=env, cwd=str(HERE), stdout=subprocess.DEVNULL)
        results[label] = json.loads(target.read_text())
    verdict("ac5a:which-code-ran", results["old"]["memory_os"] != results["new"]["memory_os"]
            and str(old_src) in results["old"]["memory_os"], old=Path(results["old"]["memory_os"]).parts[-3:],
            new=Path(results["new"]["memory_os"]).parts[-3:])
    same, differ = [], []
    for name, old in results["old"]["files"].items():
        new = results["new"]["files"][name]
        long_block = bool(new["paragraph_lines"])
        identical = old["windows"] == new["windows"] and old["error"] == new["error"]
        row = {"file": name, "characters": old["characters"], "old_windows": len(old["windows"]),
               "new_windows": len(new["windows"]), "old_error": (old["error"] or {}).get("reason"),
               "new_error": (new["error"] or {}).get("reason"), "long_paragraphs": len(new["paragraph_lines"] or [])}
        (differ if not identical else same).append({**row, "long_block": long_block})
    unexplained = [row for row in differ if not row["long_block"]]
    verdict("ac5a:identical-windows", not unexplained, texts=len(results["old"]["files"]), identical=len(same),
            different=len(differ), different_without_long_block=len(unexplained), unexplained=unexplained)
    print(json.dumps({"differ_with_long_paragraph": [r for r in differ if r["long_block"]]}))


# ---- AC-7 timing ----

def ac7(fixtures):
    import line_text_fixtures as fx
    chat = Path(fixtures) / "chat.txt"
    big = Path(fixtures).parent / "chat-1500k.txt"
    big.write_bytes(fx.chat(random.Random("t023-1.5MB"), 1_500_000).encode())
    for name, path, limit in (("chat", chat, 2.0), ("1.5MB", big, 10.0)):
        times = []
        for _ in range(3):
            started = time.perf_counter()
            item = listing(path)
            times.append(round(time.perf_counter() - started, 3))
        verdict(f"ac7:list-{name}", item["error"] is None and max(times) <= limit, characters=item["characters"],
                windows=len(item["windows"]), wall_seconds_each_run=times, limit=limit,
                paragraph_lines=item["paragraph_lines"])


def main(argv):
    command = argv[1]
    if command == "dump":
        dump(argv[2], argv[3:])
    elif command == "ac3":
        ac3(argv[2], argv[3])
    elif command == "ac5a":
        ac5a(Path(argv[2]).resolve(), argv[3], argv[4:])
    elif command == "ac7":
        ac7(argv[2])
    else:
        print(__doc__)
        return 2
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
