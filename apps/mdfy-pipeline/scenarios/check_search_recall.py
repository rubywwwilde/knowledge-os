#!/usr/bin/env python3
"""AC-16 driver of SPEC-063: retrieval of the `search` tool on question sets.

Usage:
  python3 -B check_search_recall.py --base http://127.0.0.1:PORT \
      --index DATA_DIR/search/index.sqlite3 \
      --set stand=PATH/stand.toml --set cross=PATH/cross.toml ... \
      [--world PATH/world.toml] --out DIR [--order rank|note|score] [--derive-limit 8]

Each question is sent once to the `search` tool of `<base>/mcp` (limit 50,
unitsPerNote 3, versions default). A right unit is a unit whose `context` and
full `text` (read from the index, read-only) hold all strings of one `must`
fact (questions with `must`, facts from --world) or the question's `anchor`.
The place is the `rank` of the first right unit: the unit's place in the answer
across notes (--order rank, default, as AC-16 says). The places by the older
orders, the units flattened in note order (note) and sorted by `score` (score),
are kept beside it in recall.json for comparison, and so are each answer's
`engines` (the vectors and the reranker).

--derive-limit N (SPEC-068 Amendment 1, Part C step 1) also scores the `limit` N answer from each
`limit` 50 answer, with no second call: its first N notes, `rank` renumbered 1.. over the units
kept (the prefix property). Its place is kept as `derived_place` in recall.json and its figures
are printed and written to recall.md beside the `limit` 50 ones.

The driver records each answer's `index.complete`; `incomplete` in recall.json lists the
questions whose answer said false, and the run is marked PARTIAL (also on stdout) when there is
any. Standard library only.
"""
import argparse
import json
import re
import sqlite3
import sys
import time
import tomllib
import unicodedata
import urllib.request
from pathlib import Path

PROTOCOL = "2025-06-18"
THOUSANDS = re.compile(r"(?<=\d)[   ](?=\d{3}(?!\d))")


def fold(text):
    """The earlier engine's normal form: NFKC, casefold, e for yo, single spaces, no thousands separators."""
    plain = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    return THOUSANDS.sub("", " ".join(plain.split()))


class Mcp:
    """A minimal MCP streamable-HTTP client (one session)."""

    def __init__(self, base, timeout=120):
        self.url = base.rstrip("/") + "/mcp"
        self.timeout = timeout
        self.sid = None
        self.next_id = 1

    def _post(self, body):
        headers = {"content-type": "application/json", "accept": "application/json, text/event-stream",
                   "mcp-protocol-version": PROTOCOL}
        if self.sid:
            headers["mcp-session-id"] = self.sid
        req = urllib.request.Request(self.url, json.dumps({"jsonrpc": "2.0", **body}).encode(), headers, "POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            self.sid = self.sid or resp.headers.get("mcp-session-id")
            raw = resp.read().decode("utf-8")
        if not raw.strip():
            return None
        if "id" in body:
            for line in raw.splitlines():
                if line.startswith("data:"):
                    msg = json.loads(line[5:].strip())
                    if msg.get("id") == body["id"]:
                        return msg
        return json.loads(raw) if raw.lstrip().startswith("{") else None

    def start(self):
        self.call("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                 "clientInfo": {"name": "check_search_recall", "version": "1"}})
        self._post({"method": "notifications/initialized"})

    def call(self, method, params):
        rid = self.next_id
        self.next_id += 1
        msg = self._post({"id": rid, "method": method, "params": params})
        if msg is None or "error" in msg:
            raise RuntimeError(f"{method}: {(msg or {}).get('error', 'empty answer')}")
        return msg["result"]

    def search(self, query, limit=50, units_per_note=3):
        res = self.call("tools/call", {"name": "search", "arguments": {
            "query": query, "limit": limit, "unitsPerNote": units_per_note}})
        if res.get("isError"):
            raise RuntimeError("search refused: " + json.dumps(res.get("content"))[:200])
        return res["structuredContent"]


def load_questions(path):
    p = Path(path)
    if p.suffix == ".toml":
        data = tomllib.loads(p.read_text(encoding="utf-8"))["questions"]
    else:
        data = json.loads(p.read_text(encoding="utf-8"))
    return data


def load_facts(world_path):
    if not world_path:
        return {}
    world = tomllib.loads(Path(world_path).read_text(encoding="utf-8"))
    return {f["id"]: f for f in world.get("facts", [])}


def question_facts(q, facts):
    """Alternatives for a right unit: a list of lists of folded strings (any alternative, all strings of it)."""
    if q.get("must"):
        return [[fold(s) for s in facts[k]["contains"]] for k in q["must"] if k in facts and facts[k].get("contains")]
    if q.get("anchor"):
        return [[fold(q["anchor"])]]
    return []


def held(text, alternatives):
    return any(all(s in text for s in alt) for alt in alternatives)


class Index:
    def __init__(self, path):
        self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self.cache = {}

    def meta(self):
        return {"notes": self.db.execute("select count(*) from notes").fetchone()[0],
                "units": self.db.execute("select count(*) from units").fetchone()[0]}

    def unit_text(self, content_id, unit_id):
        key = (content_id, unit_id)
        if key not in self.cache:
            row = self.db.execute("select context, text from units where content_id=? and unit_id=?", key).fetchone()
            self.cache[key] = fold(f"{row[0] or ''} {row[1] or ''}") if row else ""
        return self.cache[key]

    def indexable(self, questions_alts):
        """Ids of questions whose facts are held by at least one unit of the index (one pass over the units)."""
        todo = {qid: alts for qid, alts in questions_alts.items() if alts}
        found = set()
        for ctx, text in self.db.execute("select context, text from units"):
            blob = fold(f"{ctx or ''} {text or ''}")
            for qid in list(todo):
                if held(blob, todo[qid]):
                    found.add(qid)
                    del todo[qid]
            if not todo:
                break
        return found


def places_of(index, answer, alts):
    flat = []
    for n_i, note in enumerate(answer.get("notes", [])):
        for u in note.get("units", []):
            flat.append((note["contentId"], u["unitId"], u.get("score", 0.0), n_i, u.get("rank")))
    rank_place = note_place = score_place = None
    right = [held(index.unit_text(cid, uid), alts) for cid, uid, *_ in flat]
    for i, ok in enumerate(right, 1):
        if ok:
            note_place = i
            break
    by_score = sorted(range(len(flat)), key=lambda k: -flat[k][2])  # stable: ties stay in note order
    for i, k in enumerate(by_score, 1):
        if right[k]:
            score_place = i
            break
    ranks = [flat[k][4] for k, ok in enumerate(right) if ok and flat[k][4] is not None]
    if ranks:
        rank_place = min(ranks)
    return rank_place, note_place, score_place


def derive_answer(answer, limit):
    """The `limit`-note answer from a longer one: its first `limit` notes, the units' `rank` renumbered from 1 in their old order."""
    notes = [dict(n) for n in answer.get("notes", [])[:limit]]
    units = sorted((u for n in notes for u in n.get("units", [])), key=lambda u: u.get("rank", 0))
    renumber = {id(u): i for i, u in enumerate(units, 1)}
    for note in notes:
        note["units"] = [{**u, "rank": renumber[id(u)]} for u in note.get("units", [])]
    return {**answer, "notes": notes}


def measures(places):
    """places: list of int|None, one per answerable question."""
    n = len(places)
    mrr = sum(1 / p for p in places if p) / n if n else 0.0
    return {"questions": n, "answered": sum(1 for p in places if p), "mrr": round(mrr, 3),
            "at1": sum(1 for p in places if p and p <= 1), "at8": sum(1 for p in places if p and p <= 8),
            "at50": sum(1 for p in places if p and p <= 50)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True)
    ap.add_argument("--index", required=True)
    ap.add_argument("--set", action="append", default=[], metavar="NAME=PATH", required=True)
    ap.add_argument("--world")
    ap.add_argument("--out", required=True)
    ap.add_argument("--order", choices=("rank", "note", "score"), default="rank")
    ap.add_argument("--derive-limit", type=int, default=None, metavar="N",
                    help="also score the limit-N answer derived from each limit-50 answer (its first N notes)")
    ap.add_argument("--timeout", type=float, default=120)
    args = ap.parse_args()
    if args.derive_limit is not None and not 1 <= args.derive_limit <= 50:
        ap.error(f"--derive-limit must be from 1 to 50, not {args.derive_limit}")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    facts = load_facts(args.world)
    index = Index(args.index)
    client = Mcp(args.base, args.timeout)
    client.start()

    records, unmapped, status, incomplete = [], [], {}, []
    for spec in args.set:
        name, _, path = spec.partition("=")
        questions = load_questions(path)
        alts_of = {q["id"]: question_facts(q, facts) for q in questions}
        stand_like = any(q.get("must") for q in questions)
        indexable = index.indexable(alts_of) if stand_like else None
        for q in questions:
            qid, alts = q["id"], alts_of[q["id"]]
            unknown = not q.get("must") and not q.get("anchor")
            if not unknown and not alts:
                unmapped.append(f"{name}/{qid}: no strings (fact without `contains`, or fact missing from --world)")
            t0 = time.monotonic()
            try:
                ans = client.search(q["text"])
                err = None
            except Exception as exc:  # recorded, the run goes on
                ans, err = {"notes": []}, f"{type(exc).__name__}: {exc}"[:200]
            elapsed = int((time.monotonic() - t0) * 1000)
            status = {"search": ans.get("search"), "index": ans.get("index")}
            p_rank, p_note, p_score = places_of(index, ans, alts) if alts else (None, None, None)
            if (ans.get("index") or {}).get("complete") is False:
                incomplete.append(f"{name}/{qid}")
            derived = None
            if args.derive_limit is not None and alts:
                d_rank, d_note, d_score = places_of(index, derive_answer(ans, args.derive_limit), alts)
                derived = {"rank": d_rank, "note": d_note, "score": d_score}[args.order]
            records.append({
                "id": qid, "set": name, "kind": "unknown" if unknown else ("stand" if q.get("must") else "anchor"),
                "answerable": bool(alts), "indexable": (qid in indexable) if indexable is not None and alts else None,
                "place": {"rank": p_rank, "note": p_note, "score": p_score}[args.order],
                "derived_place": derived, "index_complete": (ans.get("index") or {}).get("complete"),
                "place_rank": p_rank, "place_note_order": p_note, "place_score_order": p_score,
                "notes": len(ans.get("notes", [])), "engines": ans.get("engines"), "elapsed_ms": elapsed,
                "error": err})

    idx = status.get("index") or {}
    complete = bool(idx.get("complete")) and not incomplete
    (out / "recall.json").write_text(json.dumps({
        "order": args.order, "derive_limit": args.derive_limit, "incomplete": incomplete,
        "answer_state": status, "index_file": index.meta(), "complete": complete,
        "unmapped": unmapped, "questions": records}, ensure_ascii=False, indent=1), encoding="utf-8")

    lines = ["# AC-16 recall", "",
             f"Places counted in units in {args.order} order; `limit` 50, `unitsPerNote` 3.",
             f"Index file: {index.meta()['notes']} notes, {index.meta()['units']} units; "
             f"last answer: `index.complete` = {str(complete).lower()}, `search.state` = "
             f"{(status.get('search') or {}).get('state')}."]
    if args.derive_limit is not None:
        lines.append(f"Derived `limit` {args.derive_limit} figures: the first {args.derive_limit} notes of each answer, `rank` renumbered.")
    if not complete:
        lines.append("**PARTIAL: the index was not complete, the figures are partial.**")
        if incomplete:
            lines.append("Answers with `index.complete` false: " + ", ".join(incomplete))
    if unmapped:
        lines += ["", "Questions with no strings to match (never right): " + ", ".join(u.split(":")[0] for u in unmapped)]
    summaries = []
    for spec in args.set:
        name = spec.partition("=")[0]
        rs = [r for r in records if r["set"] == name]
        lines += ["", f"## {name}", ""]
        if rs and all(r["kind"] == "unknown" for r in rs):
            returned = sum(1 for r in rs if r["notes"] > 0)
            lines.append(f"Questions: {len(rs)}; returning any note: {returned}.")
            summaries.append(f"{name}: {returned}/{len(rs)} return a note")
            continue
        rows = [("all answerable", [r for r in rs if r["answerable"]])]
        if any(r["indexable"] is not None for r in rs):
            rows.append(("indexable subset", [r for r in rs if r["answerable"] and r["indexable"]]))
        lines += ["| subset | questions | answered | MRR | @1 | @8 | @50 |", "|---|---|---|---|---|---|---|"]
        for label, sub in rows:
            m = measures([r["place"] for r in sub])
            lines.append(f"| {label} | {m['questions']} | {m['answered']} | {m['mrr']:.3f} | {m['at1']} | {m['at8']} | {m['at50']} |")
            summaries.append(f"{name} [{label}]: n={m['questions']} MRR {m['mrr']:.3f} @1 {m['at1']} @8 {m['at8']} @50 {m['at50']}")
            if args.derive_limit is not None:
                dm = measures([r["derived_place"] for r in sub])
                lines.append(f"| {label}, derived limit {args.derive_limit} | {dm['questions']} | {dm['answered']} | {dm['mrr']:.3f} | {dm['at1']} | {dm['at8']} | {dm['at50']} |")
                summaries.append(f"{name} [{label}] derived limit {args.derive_limit}: n={dm['questions']} MRR {dm['mrr']:.3f} "
                                 f"@1 {dm['at1']} @8 {dm['at8']} @50 {dm['at50']}")
        na = [r["id"] for r in rs if r["answerable"] and r["indexable"] is False]
        if na:
            lines.append("")
            lines.append("Not indexable (no unit holds any must fact): " + ", ".join(na))
        miss = [f"{r['id']}={r['place']}" for r in rs if r["answerable"] and (r["place"] is None or r["place"] > 8)]
        if miss:
            lines.append("")
            lines.append("Beyond place 8 or absent: " + ", ".join(miss))
        errs = [r["id"] for r in rs if r["error"]]
        if errs:
            lines.append("")
            lines.append("Errors: " + ", ".join(errs))
    (out / "recall.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for s in summaries:
        print(s)
    print(f"index.complete={str(complete).lower()} notes={idx.get('notes')} units={idx.get('units')}"
          + ("" if complete else "  (PARTIAL)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
