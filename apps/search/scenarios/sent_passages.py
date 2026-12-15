#!/usr/bin/env python3
"""Which passages would the answer be sent, per question, from search alone (SPEC-068 Amendment 1, Part C step 2, AC-14).

Usage:
  python3 -B sent_passages.py --server http://127.0.0.1:PORT --set PATH/set.toml --out SENT.jsonl \
      [--transcripts yes|no] [--compare BEFORE.jsonl] [--timeout SECONDS]

For each question of the set (a TOML file with `[[questions]]`, each with `id` and `text`: the control set's file) it makes one
`POST /notes/search` with the measurement runner's request (`limit` 8, `unitsPerNote` 3; `graph_compare.py`'s) and writes one JSONL
line to `--out`: `question`, `sent` (the passages the answer would be sent, as `contentId:unitId`, in the order sent), `complete`
(`index.complete`), `operationId`, `status` (the HTTP status; 0 when the app did not answer) and `units` (every unit of the answer
by `contentId:unitId` with its `score` and `rank`, for `--compare`). No answer is asked and nothing is paid except the search.

`sent` is what `passages_of` in `src/kos_search/answer.py` takes: the units of the answer sorted by `rank`, the first 8 left after
its skip rules. When `--transcripts no` (the default: the answer job allows no transcripts, as the stand's models file says) a
speech unit (`family` `speech`, or an `anchor` that starts `speech-s`) and every unit of a note of kind `media` are skipped; with
`yes` none is.

`--compare BEFORE.jsonl` reads the lines an earlier run wrote and prints to stdout one JSON object: `differing`, the questions
whose `sent` sets differ, each with `left` (sent before, not now), `came` (sent now, not before; each marked `beyond_cap` when its
note was returned before and the unit was not among that note's units, `unknown` when its note was not returned before, `present`
otherwise) and `comparable` (every unit both answers hold has the same `score`; false means the difference may come from the
embedding's variance between calls, not from the change); `onlyBefore` and `onlyNow` list questions found in one run only.

Exit codes: 0 every question answered and every answer said `index.complete` true; 2 the input was refused (stderr
`SENT_PASSAGES_REFUSED reason=...`: `set_unreadable`, `set_malformed`, `compare_unreadable`, `transcripts_invalid`, `out_unwritable`),
nothing is asked; 3 some question got no `200` answer (stderr `SENT_PASSAGES_FAILED question=ID status=N`); 4 every question was
answered but some answer said `index.complete` other than true (stderr `SENT_PASSAGES_INCOMPLETE question=ID`): such a run is not
reported. 3 wins over 4. The file and the comparison are written in every case where the run started. Standard library only.
"""
import argparse
import json
import sys
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

MAX_PASSAGES = 8          # as MAX_PASSAGES of answer.py
REQUEST = {"limit": 8, "unitsPerNote": 3}   # as graph_compare.py's run_question


class Refused(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def is_speech(unit: dict) -> bool:
    """As `is_speech` of answer.py."""
    return unit.get("family") == "speech" or str(unit.get("anchor") or "").startswith("speech-s")


def sent_units(result: dict, transcripts: bool) -> list[str]:
    """`contentId:unitId` of the first 8 units by `rank` after the skip rules of `passages_of` (answer.py): a speech unit and every
    unit of a note of kind `media` are skipped unless transcripts may go."""
    flat = [(note, unit) for note in result.get("notes") or [] for unit in note.get("units") or []]
    flat.sort(key=lambda pair: pair[1]["rank"])
    chosen: list[str] = []
    for note, unit in flat:
        if len(chosen) == MAX_PASSAGES:
            break
        if (is_speech(unit) or note.get("kind") == "media") and not transcripts:
            continue
        chosen.append(f"{note['contentId']}:{unit['unitId']}")
    return chosen


def all_units(result: dict) -> dict[str, dict]:
    return {f"{note['contentId']}:{unit['unitId']}": {"score": unit.get("score"), "rank": unit.get("rank")}
            for note in result.get("notes") or [] for unit in note.get("units") or []}


def post(base: str, route: str, body: dict, timeout: float):
    """(status, headers, parsed body or None). Status 0: the app did not answer."""
    request = urllib.request.Request(base.rstrip("/") + route, data=json.dumps(body, ensure_ascii=False).encode(),
                                     headers={"content-type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, headers, raw = response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        status, headers, raw = error.code, error.headers, error.read()
    except (urllib.error.URLError, OSError, TimeoutError):
        return 0, {}, None
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        parsed = None
    return status, headers, parsed


def read_questions(path: Path) -> list[dict]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Refused("set_unreadable") from None
    questions = data.get("questions")
    if not isinstance(questions, list) or not questions:
        raise Refused("set_malformed")
    seen = set()
    for q in questions:
        if not isinstance(q, dict) or not isinstance(q.get("id"), str) or not q["id"] or q["id"] in seen \
                or not isinstance(q.get("text"), str) or not q["text"]:
            raise Refused("set_malformed")
        seen.add(q["id"])
    return questions


def ask(server: str, question: dict, transcripts: bool, timeout: float) -> dict:
    status, headers, body = post(server, "/notes/search", {"query": question["text"], **REQUEST}, timeout)
    line = {"question": question["id"], "status": status, "sent": [], "complete": None, "operationId": None, "units": {}}
    if status == 200 and isinstance(body, dict):
        index = body.get("index")
        complete = index.get("complete") if isinstance(index, dict) else None
        line.update(sent=sent_units(body, transcripts), complete=complete if isinstance(complete, bool) else None,
                    operationId=headers.get("x-operation-id") or body.get("operationId"), units=all_units(body))
    return line


def compare(before: list[dict], now: list[dict]) -> dict:
    """The questions whose sent passages differ as sets, each with what left and came and whether the pair is comparable."""
    old = {line["question"]: line for line in before}
    new = {line["question"]: line for line in now}
    differing = []
    for qid in (q for q in new if q in old):
        a, b = old[qid], new[qid]
        if set(a["sent"]) == set(b["sent"]):
            continue
        returned = {key.split(":", 1)[0]: set() for key in a["units"]}
        for key in a["units"]:
            returned[key.split(":", 1)[0]].add(key)
        shared = set(a["units"]) & set(b["units"])
        marks = {}
        for key in b["sent"]:
            if key in set(a["sent"]):
                continue
            note = key.split(":", 1)[0]
            marks[key] = "unknown" if note not in returned else ("present" if key in a["units"] else "beyond_cap")
        differing.append({"question": qid, "left": [k for k in a["sent"] if k not in set(b["sent"])],
                          "came": marks, "comparable": all(a["units"][k]["score"] == b["units"][k]["score"] for k in shared)})
    return {"differing": differing, "onlyBefore": [q for q in old if q not in new], "onlyNow": [q for q in new if q not in old]}


def read_lines(path: Path) -> list[dict]:
    try:
        return [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines() if row.strip()]
    except (OSError, ValueError):
        raise Refused("compare_unreadable") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    parser.add_argument("--server", required=True)
    parser.add_argument("--set", required=True, type=Path, dest="set_file")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--transcripts", default="no")
    parser.add_argument("--compare", type=Path, default=None)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args(argv)
    try:
        if args.transcripts not in ("yes", "no"):
            raise Refused("transcripts_invalid")
        questions = read_questions(args.set_file)
        before = read_lines(args.compare) if args.compare else None
        try:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text("", encoding="utf-8")
        except OSError:
            raise Refused("out_unwritable") from None
    except Refused as refused:
        print(f"SENT_PASSAGES_REFUSED reason={refused.reason}", file=sys.stderr)
        return 2
    lines, failed, incomplete = [], [], []
    for q in questions:
        line = ask(args.server, q, args.transcripts == "yes", args.timeout)
        lines.append(line)
        if line["status"] != 200:
            failed.append(q["id"])
            print(f"SENT_PASSAGES_FAILED question={q['id']} status={line['status']}", file=sys.stderr)
        elif line["complete"] is not True:
            incomplete.append(q["id"])
            print(f"SENT_PASSAGES_INCOMPLETE question={q['id']}", file=sys.stderr)
    args.out.write_text("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines), encoding="utf-8")
    if before is not None:
        print(json.dumps(compare(before, lines), ensure_ascii=False, indent=1))
    return 3 if failed else 4 if incomplete else 0


if __name__ == "__main__":
    sys.exit(main())
