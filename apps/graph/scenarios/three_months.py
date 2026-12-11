"""The "Three months" scenario of SPEC-070: build the claims of the invented world, and measure the volume.

    three_months.py build   --world FILE --text DIR --corpus DIR --table FILE --out DIR
    three_months.py measure --url URL --data DIR --lake-data DATA_DIR --out FILE [--logs FILE...] [--reads-only]

The world, its documents and the hand-made table live outside the repository and are given by path; nothing of their text is
copied here. Standard library only. Messages on stderr hold fact IDs and document paths of the invented world, never its text.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import re
import sqlite3
import statistics
import sys
import tomllib
import time
from pathlib import Path

from kos_graph import dates
from kos_graph.claims import number_canonical

NBSP = " "
CHAT = re.compile(r"^\*\*[^*]+\*\* \((\d{4}-\d{2}-\d{2}) \d{2}:\d{2}\):")
FRONT_DATE = re.compile(r'^date: "(\d{4}-\d{2}-\d{2})"', re.M)


def sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def norm(text: str) -> str:
    return text.replace(NBSP, " ").replace("\\$", "$")


def slug(path: str) -> str:
    base = re.sub(r"\.[A-Za-z0-9]+$", "", path)
    return re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")


class BuildError(Exception):
    pass


def text_path(text_dir: Path, doc: str) -> Path:
    with_md = text_dir / (doc + ".md")
    return with_md if with_md.exists() else text_dir / doc


def line_table(raw: bytes):
    """[(line text, start byte, end byte)] by `splitlines`, the end excluding the line break."""
    out, pos = [], 0
    text = raw.decode("utf-8")
    for chunk in text.splitlines(keepends=True):
        body = chunk.rstrip("\r\n") if chunk.endswith(("\r\n", "\n", "\r")) else chunk
        # splitlines also splits on other separators; the break is whatever the chunk ends with
        stripped = body
        for sep in ("\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", " ", " "):
            if stripped.endswith(sep):
                stripped = stripped[: -len(sep)]
                break
        start = pos
        pos += len(chunk.encode("utf-8"))
        out.append((stripped, start, start + len(stripped.encode("utf-8"))))
    return out


class World:
    def __init__(self, world_path, text_dir, corpus_dir, table_path):
        self.w = tomllib.load(open(world_path, "rb"))
        self.text_dir, self.corpus_dir = Path(text_dir), Path(corpus_dir)
        self.table = tomllib.load(open(table_path, "rb"))
        self.claim_rows = {(c["fact"], c["doc"]): c for c in self.table.get("claim", [])}
        self.docs = {d["path"]: d for d in self.w["docs"]}
        self.ents = {e["key"]: e for e in self.w["entities"]}
        groups = collections.defaultdict(list)
        for f in self.w["facts"]:
            groups[(f["subject"], f["property"])].append(f)
        self.changing = [g for g, v in groups.items() if any(x.get("kind") == "superseded" for x in v) and g[1] != "Name"]
        self.groups = {g: sorted(groups[g], key=lambda f: f["valid_from"]) for g in self.changing}
        self.today = self.w.get("today")

    def entity_type(self, key):
        return self.table["entity_types"][self.ents[key]["type"]]

    def class_key(self, subject_key, prop):
        return self.table["classes"][f"{self.ents[subject_key]['type']}|{prop}"]


def build_claims(world: World, refuse) -> list:
    claims = []
    for g in world.changing:
        for vi, f in enumerate(world.groups[g]):
            for d in f["docs"]:
                claims.append(_claim(world, g, vi, f, d, refuse))
    return [c for c in claims if c]


def _claim(world: World, g, vi, f, doc, refuse):
    fid = f["id"]
    if doc not in world.docs:
        return refuse(fid, doc, "the world names a document it does not have")
    path = text_path(world.text_dir, doc)
    corpus = world.corpus_dir / doc
    if not path.exists() or not corpus.exists():
        return refuse(fid, doc, "a document file is missing")
    raw = path.read_bytes()
    lines = line_table(raw)
    row = world.claim_rows.get((fid, doc), {})
    hits = [i + 1 for i, (l, _, _) in enumerate(lines) if all(norm(c).lower() in norm(l).lower() for c in f["contains"])]
    line = row.get("line") or (hits[0] if len(hits) == 1 else None)
    if line is None:
        return refuse(fid, doc, f"no single line holds the strings ({len(hits)} lines do) and the table names none")
    if line not in hits:
        return refuse(fid, doc, f"line {line} of the table does not hold the strings")
    quote, start, end = lines[line - 1]
    match = FRONT_DATE.search(raw.decode("utf-8"))
    doc_date = dt.date.fromisoformat(match[1]) if match else None
    if "time" in row:
        mentions = [(t["as_written"], t["kind"]) for t in row["time"]]
    else:
        m = CHAT.match(quote)
        mentions = [(m[1], "holds_at")] if m else []
    for written, _ in mentions:
        if written not in quote:
            return refuse(fid, doc, "a time mention is not in its quote")
    ref_date, ref_rule = dates.choose_reference(doc_date, None, None)
    entity = world.ents[f["subject"]]
    cls = world.class_key(f["subject"], f["property"])
    claim = {"origin": "model", "subject": {"ref": "three-months:" + f["subject"]}, "relation": cls, "quote": quote,
             "unit": f"line-{line}", "byte_range": [start, end]}
    if mentions:
        claim["time"] = [{"as_written": w, "kind": k} for w, k in mentions]
    try:
        value_ref = dates.value_reference(mentions, ref_date)
        if "number" in f:
            claim["value"] = {"number": number_canonical(str(f["number"]))}
        elif "date" in f:
            written = f["contains"][0]
            if written not in quote:
                return refuse(fid, doc, "the date value is not in its quote")
            claim["value"] = {"date": written}
            got = dates.resolve(written, value_ref)
            if got.lo != f["date"] or got.precision != "day":
                return refuse(fid, doc, "the date value resolves to another day than the world's")
        elif f.get("value") in world.ents:
            member = world.table["members"].get(f["value"])
            claim["object"] = {"member": member} if member else {"ref": "three-months:" + f["value"]}
        else:
            claim["value"] = {"text": f.get("value") or f.get("statement")}
        iv = dates.interval(mentions, ref_date)
    except dates.DateError as e:
        return refuse(fid, doc, f"the resolver refuses: {e.reason}")
    a, b = iv.valid_from or dt.date.min, iv.valid_to or dt.date.max
    wa, wb = f["valid_from"], f.get("valid_to") or dt.date.max
    overlap = a <= wb and wa <= b
    reason = row.get("belief_time")
    if not overlap and not reason:
        return refuse(fid, doc, "the interval is outside the world's validity and the table gives no reason")
    return {"fact": fid, "group": g, "version": vi, "doc": doc, "claim": claim, "line": line, "doc_date": doc_date,
            "interval": iv, "validity": (f["valid_from"], f.get("valid_to")), "belief_time": reason if not overlap else None,
            "arrives": world.docs[doc]["arrives"], "unit_bytes": (start, end), "subject": f["subject"],
            "value_entity": f.get("value") if f.get("value") in world.ents else None,
            "marked_not_needed": bool(reason and overlap), "corpus": corpus, "text": path}


def declaration(world: World, key: str) -> dict:
    e = world.ents[key]
    return {"ref": "three-months:" + key, "type": world.entity_type(key), "name": e["name"], "aliases": list(e.get("aliases", []))}


def batch_for(world: World, doc: str, items: list, *, content=None, note=None, epoch=1, complete=True) -> dict:
    items = sorted(items, key=lambda c: (c["line"], c["fact"]))
    corpus_bytes = (world.corpus_dir / doc).read_bytes()
    text_bytes = text_path(world.text_dir, doc).read_bytes()
    return {"format": "kos-graph.claims/1",
            "source": {"file": "three-months:" + doc, "content_id": content or sha(corpus_bytes), "note_epoch": epoch,
                       "note_content_id": note or sha(text_bytes),
                       "reference": {"document_date": items[0]["doc_date"].isoformat() if items[0]["doc_date"] else None,
                                     "meeting_date": None, "modified_at": None}, "complete": complete},
            "objects": [declaration(world, k) for k in dict.fromkeys(
                [c["subject"] for c in items] + [c["value_entity"] for c in items if c["value_entity"]
                                                 and "ref" in c["claim"].get("object", {})])],
            "claims": [c["claim"] for c in items]}


def dump(batches, path):
    path.write_text("".join(json.dumps(b, ensure_ascii=False) + "\n" for b in batches), encoding="utf-8")


def cmd_build(a) -> int:
    world = World(a.world, a.text, a.corpus, a.table)
    problems = []

    def refuse(fact, doc, why):
        problems.append((fact, doc, why))
        sys.stderr.write(f"build refused: fact={fact} doc={doc}: {why}\n")
        return None

    claims = build_claims(world, refuse)
    if problems:
        return 1
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    by_doc = collections.defaultdict(list)
    for c in claims:
        by_doc[c["doc"]].append(c)
    order = sorted(by_doc, key=lambda d: world.docs[d]["arrives"])
    for old in out.glob("*.jsonl"):
        old.unlink()
    batches = []
    for n, doc in enumerate(order, 1):
        b = batch_for(world, doc, by_doc[doc])
        batches.append(b)
        dump([b], out / f"{n:02d}-{slug(doc)}.jsonl")
    dump(batches, out / "all.jsonl")
    exceptions = [c for c in claims if c["belief_time"]]
    marked_not_needed = [c["fact"] for c in claims if c["marked_not_needed"]]
    oracle = {"claims": [{"fact": c["fact"], "group": list(c["group"]), "version": c["version"], "doc": c["doc"],
                          "world_valid_from": str(c["validity"][0]), "world_valid_to": str(c["validity"][1]),
                          "valid_from": str(c["interval"].valid_from), "valid_to": str(c["interval"].valid_to),
                          "time_kind": c["interval"].time_kind, "belief_time": c["belief_time"]} for c in claims],
              "groups": {"|".join(g): [{"fact": f["id"], "valid_from": str(f["valid_from"]),
                                        "valid_to": str(f.get("valid_to")), "kind": f.get("kind")} for f in fs]
                         for g, fs in world.groups.items()},
              "arrival_order": [{"batch": n, "doc": d, "arrives": world.docs[d]["arrives"]} for n, d in enumerate(order, 1)]}
    (out / "oracle.json").write_text(json.dumps(oracle, ensure_ascii=False, indent=1), encoding="utf-8")
    summary = {"groups": len(world.groups), "versions": sum(len(v) for v in world.groups.values()), "claims": len(claims),
               "documents": len(order), "arrivals": [world.docs[d]["arrives"] for d in order],
               "exceptions": len(exceptions), "exception_facts": [[c["fact"], c["doc"]] for c in exceptions],
               "marked_not_needed": marked_not_needed}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    _withdrawal_batches(world, claims, out)
    print(json.dumps({k: v for k, v in summary.items() if k not in ("exception_facts",)}, ensure_ascii=False))
    return 0


def _withdrawal_batches(world: World, claims: list, out: Path) -> None:
    """The six batches of the home-lab journal, in order (SPEC-070 AC-13)."""
    doc = "homelab/journal.md"
    mine = [c for c in claims if c["doc"] == doc]
    if not mine:
        return
    by_fact = {c["fact"]: c for c in mine}
    server_line = {by_fact[f]["line"] for f in ("hw_runs_2", "hw_model_2") if f in by_fact}
    personal = by_fact.get("hermes_runs_2")
    for f in out.glob("withdrawal-*.jsonl"):
        f.unlink()
    raw = text_path(world.text_dir, doc).read_bytes()
    original_note = sha(raw)
    corpus_id = sha((world.corpus_dir / doc).read_bytes())
    lines = line_table(raw)
    kept = [l for i, (l, _, _) in enumerate(lines, 1) if i not in server_line]
    new_text = ("\n".join(kept) + "\n").encode("utf-8")
    renumbered = []
    new_lines = line_table(new_text)
    # the claims of the new version: the lines that moved are found again by their text
    by_text = {l: (i + 1, s, e) for i, (l, s, e) in enumerate(new_lines)}
    for c in mine:
        if c["line"] in server_line:
            continue
        n, s, e = by_text[c["claim"]["quote"]]
        copy = dict(c, line=n)
        copy["claim"] = dict(c["claim"], unit=f"line-{n}", byte_range=[s, e])
        renumbered.append(copy)

    def build(items, **kw):
        return batch_for(world, doc, items, **kw)

    others = [c for c in mine if personal is None or c["fact"] != personal["fact"]]
    batches = [
        build(renumbered, content=sha(new_text), note=sha(new_text), epoch=1),
        build(mine, content=corpus_id, note=original_note, epoch=2),
        build(others, content=corpus_id, note=original_note, epoch=3),
        build(mine, content=corpus_id, note=original_note, epoch=4),
        build(mine[:-1], content=corpus_id, note=original_note, epoch=5, complete=False),
    ]
    sixth = build(mine[:-1], content=corpus_id, note=original_note, epoch=6)
    sixth["claims"].append({"origin": "model", "subject": {"ref": "three-months:" + mine[0]["subject"]},
                            "relation": "no_such_class", "quote": mine[0]["claim"]["quote"]})
    batches.append(sixth)
    for n, b in enumerate(batches, 1):
        dump([b], out / f"withdrawal-{n}.jsonl")
    (out / "withdrawal-notes.json").write_text(json.dumps({
        "file": "three-months:" + doc, "dropped_server_facts": [f for f in ("hw_runs_2", "hw_model_2") if f in by_fact],
        "personal_agent_fact": personal["fact"] if personal else None,
        "steps": ["1: a new version without the server line", "2: the original content, epoch 2",
                  "3: the original, epoch 3, without the personal agent's move", "4: epoch 4, all claims",
                  "5: epoch 5, complete false, one claim missing", "6: epoch 6, complete, one refused claim added"]},
        indent=1), encoding="utf-8")


# ---------------------------------------------------------------- measure

PARTS = ("schema", "identity", "assertion", "status", "projection")
KIND_PART = {"marker": "schema", "registry": "schema", "identity": "identity", "assertion": "assertion",
             "status": "status", "projection": "projection"}
_LOG = re.compile(r"\[IMP:\d+\]\[(\w+)\]\[(\w+)\] (.*)$")


def pct(values, p):
    if not values:
        return None
    values = sorted(values)
    k = max(0, min(len(values) - 1, round(p / 100 * (len(values) - 1))))
    return values[k]


def _stat(path: Path) -> int:
    return path.stat().st_size if path.exists() else 0


def _du(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) if path.exists() else 0


def read_logs(paths):
    """[(block, fields)] of every event of the given run logs, in file order."""
    rows = []
    for p in paths:
        for line in Path(p).read_text(encoding="utf-8", errors="replace").splitlines():
            m = _LOG.search(line)
            if m:
                rows.append((m[2], dict(kv.split("=", 1) for kv in m[3].split() if "=" in kv)))
    return rows


def per_event_bytes(basis: dict, events: int) -> dict:
    """Bytes per event: the growth since the schema over the entry's events, or, with no snapshot, the total over all events."""
    return {k: round(basis[k] / max(events, 1), 2) for k in basis}


def _bytes(lake_data: Path) -> dict:
    sync = lake_data / "sync.sqlite"
    return {"sync_sqlite": _stat(sync) + _stat(Path(str(sync) + "-wal")), "lake_dir": _du(lake_data / "lake")}


def _sample(fn, n=30):
    times = []
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        times.append(time.perf_counter() - t0)
    return times


def _read_samples(client, store, marker, ids) -> dict:
    assertion_type = ids[("object_type", "assertion")]
    objects = client.list_objects(assertion_type)
    subjects = collections.Counter(r["subject_id"] for r in store.execute(
        "SELECT subject_id FROM asrt_assertions WHERE lake_marker=?", (marker,)))
    busiest = subjects.most_common(1)[0][0] if subjects else None
    first = objects[0]["id"] if objects else None
    samples = {"get_object_assertion": (lambda: client.get_object(first)) if first else None,
               "get_object_busiest_subject": (lambda: client.get_object(busiest)) if busiest else None,
               "get_object_member_current": lambda: client.get_object(ids[("member", "assertion_status.current")]),
               "get_object_member_holds_at": lambda: client.get_object(ids[("member", "time_kind.holds_at")]),
               "list_objects_assertion": lambda: client.list_objects(assertion_type)}
    out = {}
    for name, fn in samples.items():
        if fn:
            t = _sample(fn)
            out[name] = {"n": len(t), "p50_ms": round(pct(t, 50) * 1000, 3), "p95_ms": round(pct(t, 95) * 1000, 3),
                         "max_ms": round(max(t) * 1000, 3), "assertions_at_sampling": len(objects)}
    return out


def cmd_measure(a) -> int:
    from kos_graph.lake import LakeClient
    client = LakeClient(a.url, "measure-" + time.strftime("%Y%m%dT%H%M%S"))
    store = sqlite3.connect(f"file:{Path(a.data) / 'graph.sqlite'}?mode=ro", uri=True)
    store.row_factory = sqlite3.Row
    marker = store.execute("SELECT value FROM meta WHERE key='test_lake_marker'").fetchone()[0]
    ids = {(r["kind"], r["key"]): r["lake_id"] for r in store.execute("SELECT * FROM asrt_registry_ids WHERE lake_marker=?", (marker,))}
    out: dict = {"format": "kos-graph.measure/1", "reads_only": bool(a.reads_only), "read_samples": _read_samples(client, store, marker, ids)}
    if a.bytes_only:
        out = {"format": "kos-graph.measure-bytes/1", "bytes": _bytes(Path(a.lake_data))}
    elif not a.reads_only:
        out.update(_measure_entry(a, client, store, marker, ids))
    Path(a.out).write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("claims", "assertions", "status_changes") if k in out} or {"written": a.out}))
    return 0


def _operations(db, run_ids):
    """{run_id: [(first seq, [(name, args)...])]}: the Lake events of each run, grouped by the app's operation."""
    ops = collections.defaultdict(dict)
    for seq, name, args in db.execute("SELECT seq_num, name, args FROM events ORDER BY seq_num"):
        try:
            payload = json.loads(args)
        except ValueError:
            continue
        client = (payload.get("client") or "")
        run = client.removeprefix("kos-graph/") if client.startswith("kos-graph/") else None
        if run in run_ids:
            op = payload.get("operation") or f"seq{seq}"
            ops[run].setdefault(op, [seq, []])[1].append((name, payload))
    return {run: sorted(group.values(), key=lambda g: g[0]) for run, group in ops.items()}


def _measure_entry(a, client, store, marker, ids) -> dict:
    out: dict = {}
    rows = _read_log_runs(a.logs)
    run_ids = list(rows)
    claims = sum(int(f.get("claims", 0)) for r in rows.values() for b, f in r if b == "BATCH_RECEIVED")
    assertion_rows = store.execute("SELECT key, lake_id, subject_id FROM asrt_assertions WHERE lake_marker=? AND state='written'", (marker,)).fetchall()
    by_key16 = {r["key"][3:19]: r for r in assertion_rows}
    out["claims"], out["assertions"] = claims, len(assertion_rows)
    out["status_changes"] = sum(1 for r in rows.values() for b, f in r if b == "STATUS_CHANGED")
    writes = {run: [(f.get("tool"), f.get("kind"), f.get("write_key"), f.get("lake_id"), float(f.get("ms", 0)))
                    for b, f in r if b == "LAKE_WRITE"] for run, r in rows.items()}
    out["projection_writes"] = sum(1 for w in writes.values() for x in w if x[1] == "projection")
    out["identity_writes"] = sum(1 for w in writes.values() for x in w if x[1] == "identity")
    values = [sum(len(p["values"]) for p in client.get_object(r["lake_id"])["properties"]) for r in assertion_rows]
    out["values_per_assertion"] = {"mean": round(statistics.mean(values), 3) if values else None, "min": min(values, default=None),
                                   "max": max(values, default=None), "estimate_of_decision_328": "8 to 10"}
    db = sqlite3.connect(f"file:{Path(a.lake_data) / 'sync.sqlite'}?mode=ro", uri=True)
    ops = _operations(db, set(run_ids))
    parts, exact = collections.Counter(), True
    per_assertion, per_status, per_subject_events = collections.Counter(), [], collections.Counter()
    for run in run_ids:
        group, wr = ops.get(run, []), writes[run]
        if len(group) != len(wr):
            exact = False
            out.setdefault("split_mismatch", []).append({"run": run, "operations": len(group), "writes": len(wr)})
            continue
        for (seq, evs), (tool, kind, key, lake_id, _ms) in zip(group, wr):
            part = KIND_PART.get(kind, "projection")
            parts[part] += len(evs)
            if part == "assertion":
                per_assertion[key] += len(evs)
            if part == "status":
                per_status.append(len(evs))
            subject = by_key16[key]["subject_id"] if key in by_key16 else lake_id
            per_subject_events[subject] += len(evs)
    total = sum(parts.values())
    out["events"] = {"total": total, **{p: parts.get(p, 0) for p in PARTS}, "split_exact": exact,
                     "per_assertion": {"mean": round(statistics.mean(per_assertion.values()), 3) if per_assertion else None,
                                       "p50": pct(list(per_assertion.values()), 50), "max": max(per_assertion.values(), default=None)},
                     "per_status_change": round(statistics.mean(per_status), 3) if per_status else None,
                     "total_in_lake": db.execute("SELECT COUNT(*) FROM events").fetchone()[0]}
    per_subject = collections.Counter(r["subject_id"] for r in assertion_rows)
    out["per_subject"] = {"subjects": len(per_subject), "assertions_mean": round(statistics.mean(per_subject.values()), 3),
                          "assertions_max": max(per_subject.values()),
                          "events_mean": round(statistics.mean(per_subject_events[s] for s in per_subject), 3),
                          "events_max": max(per_subject_events[s] for s in per_subject)}
    after = _bytes(Path(a.lake_data))
    before = json.loads(Path(a.after_schema).read_text())["bytes"] if a.after_schema else None
    growth = {k: after[k] - before[k] for k in after} if before else None
    basis = growth or after
    entry_events = total - parts.get("schema", 0)  # the entry's events: the runs' events without the schema's
    out["bytes"] = {"after_schema": before, "after_entry": after, "growth": growth,
                    "entry_events": entry_events,
                    "per_event_basis": "growth over the entry's events" if growth else "TOTAL size / the run's events (no after-schema snapshot was given)",
                    "per_event": per_event_bytes(basis, entry_events if growth else total)}
    lat = collections.defaultdict(list)
    for w in writes.values():
        for tool, _k, _key, _id, ms in w:
            lat[tool].append(ms)
    out["latency"] = {"writes_ms": {t: {"n": len(v), "p50": pct(v, 50), "p95": pct(v, 95), "max": max(v)} for t, v in lat.items()}}
    earlier = [json.loads(Path(p).read_text())["read_samples"] for p in (a.earlier or [])]
    out["extrapolation"] = _extrapolate(out, earlier + [out_samples(client, store, marker, ids)])
    return out


def out_samples(client, store, marker, ids):
    return _read_samples(client, store, marker, ids)


def _read_log_runs(paths):
    runs = collections.defaultdict(list)
    for p in paths or []:
        for block, f in read_logs([p]):
            if "run_id" in f:
                runs[f["run_id"]].append((block, f))
    return runs


def _fit(points):
    """Least squares y = a + b*x; None when the points do not give a line."""
    n = len(points)
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    if n < 2 or len(set(xs)) < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    b = sum((x - mx) * (y - my) for x, y in points) / sum((x - mx) ** 2 for x in xs)
    return {"a": my - b * mx, "b": b, "points": n}


def _extrapolate(out: dict, samples_by_stage: list) -> dict:
    ev, claims, assertions = out["events"], max(out["claims"], 1), max(out["assertions"], 1)
    e_a = ev["assertion"] / assertions
    r = out["status_changes"] / assertions
    e_s = ev["status"] / max(out["status_changes"], 1)
    p = (ev["projection"] + ev["identity"]) / claims
    k = 17
    per_claim = e_a + r * e_s + p
    result = {"formula": "E(N) = N*k*(e_a + r*e_s + p); bytes of sync.sqlite and of lake/ = E(N) * their bytes per event; "
                         "a sampled read takes a + b*N*k seconds, a and b fitted by least squares to the samples (x = assertions "
                         "at sampling, standing for N*k)", "k_assumed": k, "k_basis": "an earlier product experiment: 502 facts from 30 notes",
              "e_a": e_a, "e_s": e_s, "r": r, "p": p, "events_per_claim": per_claim, "points": {}, "reads": {}}
    for n in (1000, 10000, 100000):
        events = n * k * per_claim
        result["points"][str(n)] = {"events": events, "sync_sqlite_bytes": events * out["bytes"]["per_event"]["sync_sqlite"],
                                    "lake_dir_bytes": events * out["bytes"]["per_event"]["lake_dir"]}
    for name in samples_by_stage[-1]:
        pts = [(s[name]["assertions_at_sampling"], s[name]["p50_ms"] / 1000) for s in samples_by_stage if name in s]
        fit = _fit(pts)
        entry = {"fit": fit, "samples": pts}
        if fit and fit["b"] < 0:
            entry["not_fitted"] = "slope_negative"  # the samples are kept; a negative slope predicts nothing
        elif fit:
            entry.update({str(n): fit["a"] + fit["b"] * n * k for n in (1000, 10000, 100000)})
        result["reads"][name] = entry
    return result


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    for name in ("world", "text", "corpus", "table", "out"):
        b.add_argument("--" + name, required=True)
    m = sub.add_parser("measure")
    for name in ("url", "data", "lake-data", "out"):
        m.add_argument("--" + name, required=True)
    m.add_argument("--logs", nargs="*", default=[], help="the stderr logs of the runs whose events are measured")
    m.add_argument("--reads-only", action="store_true", help="only the read samples (after batches 10 and 20)")
    m.add_argument("--bytes-only", action="store_true", help="only the sizes of sync.sqlite and lake/ (after the schema)")
    m.add_argument("--after-schema", help="the --bytes-only file written after the schema")
    m.add_argument("--earlier", nargs="*", default=[], help="earlier --reads-only files, for the fit")
    a = p.parse_args(argv)
    return cmd_build(a) if a.cmd == "build" else cmd_measure(a)


if __name__ == "__main__":
    sys.exit(main())
