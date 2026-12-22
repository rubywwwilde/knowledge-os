"""AC-7 of SPEC-326: find strings of the test data in the lines a change adds.

    python3 scan_added_strings.py --set SET_DIR --repo REPO_DIR --base REV [--paths P ...]

Reads `entities.json` and `links.jsonl` of `--set` (the public or the hidden part; the caller says which) and the added lines of
`git diff REV` under the given paths of the repository. It looks, case-folded and exact, for three kinds of string: each surface form of
`entities.json`; each `links.jsonl` object that holds a capitalised word or a digit; each complete span of 4 or more tokens. It prints
the hits as JSON lines (the kind, the file, the line number; never the added text beyond the matched string) and exits 1 when there is
one. It writes nothing and calls no model."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


def fold(text: str) -> str:
    return " ".join(str(text).casefold().split())


def needles(set_dir: Path) -> dict:
    entities = json.loads((set_dir / "entities.json").read_text(encoding="utf-8"))
    found = {}

    def add(text, kind):
        key = fold(text)
        if len(key) >= 3:
            found.setdefault(key, kind)

    def walk(value, depth=0):
        if isinstance(value, dict):
            for key, inner in value.items():
                if depth:                      # the top level holds group names ("persons"), not surface forms
                    add(key, "entity")
                walk(inner, depth + 1)
        elif isinstance(value, list):
            for inner in value:
                walk(inner, depth + 1)
        elif isinstance(value, str):
            add(value, "entity")
    walk(entities)
    for line in (set_dir / "links.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        link = json.loads(line)
        obj = str(link.get("object") or "")
        if re.search(r"[A-ZА-ЯЁӘҒҚҢӨҰҮҺІ]|\d", obj):
            add(obj, "link_object")
        span = str(link.get("span") or "")
        if len(span.split()) >= 4:
            add(span, "span")
    return found


def added_lines(repo: Path, base: str, paths) -> list:
    out = subprocess.run(["git", "-C", str(repo), "diff", "--no-color", "-U0", base, "--", *paths], capture_output=True, text=True, check=True).stdout
    current, number, rows = None, 0, []
    for line in out.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
        elif line.startswith("@@"):
            match = re.search(r"\+(\d+)", line)
            number = int(match.group(1)) - 1 if match else 0
        elif line.startswith("+") and not line.startswith("+++"):
            number += 1
            rows.append((current, number, line[1:]))
    new = subprocess.run(["git", "-C", str(repo), "ls-files", "--others", "--exclude-standard", "--", *paths],
                         capture_output=True, text=True, check=True).stdout.split("\n")
    for file in filter(None, new):                      # a file not yet added: every line is an addition
        try:
            lines = (repo / file).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        rows.extend((file, n, text) for n, text in enumerate(lines, 1))
    return rows


def base_text(repo: Path, base: str, file: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), "show", f"{base}:{file}"], capture_output=True, text=True)
    return fold(done.stdout) if done.returncode == 0 else ""


def scan(set_dir: Path, repo: Path, base: str, paths) -> list:
    """A string is an addition of this change only when the file holds it more times now than at `base` (occurrence counts per file),
    so a line that merely changed beside an old name is not a hit, and a second copy of an old name is."""
    wanted = needles(set_dir)
    hits = []
    before, after = {}, {}
    for file, number, text in added_lines(repo, base, paths):
        folded = fold(text)
        if file not in before:
            before[file] = base_text(repo, base, file)
            try:
                after[file] = fold((repo / file).read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                after[file] = ""
        for key, kind in wanted.items():
            if key in folded and after[file].count(key) > before[file].count(key):
                hits.append({"kind": kind, "file": file, "line": number, "string": key})
    return hits


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", required=True, type=Path)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--base", required=True)
    parser.add_argument("--paths", nargs="*", default=["apps"])
    args = parser.parse_args(argv)
    hits = scan(args.set, args.repo, args.base, args.paths)
    for hit in hits:
        sys.stdout.write(json.dumps(hit, ensure_ascii=False) + "\n")
    return 1 if hits else 0


if __name__ == "__main__":
    raise SystemExit(main())
