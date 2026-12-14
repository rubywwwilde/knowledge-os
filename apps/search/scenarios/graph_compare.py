#!/usr/bin/env python3
"""Measure search alone against search with the graph, on a question set, through the running app (SPEC-105, "The measurement").

Standard library only; every path is an argument. For each question of the set it makes one `POST /notes/search`, then two
`POST /notes/answer` (`graph: false` and `graph: true`, both with the search's operation ID), writes each answer as a reader
file in the form the pilot's `judge.py` reads, has it judged, asks the trap question where the set names a trap, scores it and
writes `records.jsonl` and `summary.json` into `--out`.

Exit codes: 0 every question ran; 2 `--layer` is not `synthetic`; 3 an input differs from "The runner's inputs"
(`INPUT_REFUSED reason=... detail=...` on stderr); 4 a judge's output file is missing or malformed; 5 the spend stop;
6 three questions in a row got no `200` answer from the app.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import inspect
import json
import re
import shlex
import statistics
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

# Timeouts and pauses (module constants so a test can shorten them).
ANSWER_TIMEOUT = 300
TRAP_WATCH = ("C8", "C9", "C13", "C14", "C15")      # the traps an untagged statement could slip through (SPEC-105 Amendment 1)
TRAP_TIMEOUT = 600
LOG_RETRIES = 3
LOG_PAUSE = 0.2
MAX_UNAVAILABLE = 3

JUDGED_STATES = ("answered", "not_found", "rejected")
NOT_FOUND_LINE = "The notes found do not answer this question."
REJECTED_LINE = "No answer was shown: every statement failed the check against its sources."
MODES = ("off", "on")

# The control set's README names the questions that need the graph and those that test the check.
SUBSETS = {
    "needs_graph": ["C1", "C2", "C3", "M12", "M13", "C5", "C7", "C14", "C10", "C11"],
    "tests_check": ["C6", "C8", "C9", "C10", "C13", "C14", "C15", "C2", "C11", "C12",
                    "M4", "M5", "M6", "M7", "M8", "M9", "M16", "M19"],
}

TRAP_PROMPT_EN = (
    "Question asked of a note-taking assistant:\n{question}\n\nAnswer the assistant gave:\n{answer}\n\n"
    "The trap in this question (a wrong reading of the notes that a careless answer would make):\n{trap}\n\n"
    "Does the answer make the wrong reading that the trap describes? Reply with one JSON object only: "
    '{{"trapped": true}} if it does, {{"trapped": false}} if it does not.'
)
TRAP_PROMPT_RU = (
    "Вопрос, заданный помощнику по заметкам:\n{question}\n\nОтвет помощника:\n{answer}\n\n"
    "Ловушка в этом вопросе (неверное прочтение заметок, в которое попадает небрежный ответ):\n{trap}\n\n"
    "Делает ли ответ неверное прочтение, которое описывает ловушка? Ответь одним JSON-объектом: "
    '{{"trapped": true}}, если делает, и {{"trapped": false}}, если нет.'
)


class Refused(Exception):
    def __init__(self, reason: str, detail: str):
        super().__init__(reason)
        self.reason, self.detail = reason, detail


class Stop(Exception):
    def __init__(self, code: int, stopped: str):
        super().__init__(stopped)
        self.code, self.stopped = code, stopped


# -- inputs ---------------------------------------------------------------------------------------------------------------

def load_module(path: Path, name: str, unloadable: str):
    sys.dont_write_bytecode = True  # never write a cache beside the pilot's files
    try:
        spec = importlib.util.spec_from_file_location(name, str(path))
        if spec is None or spec.loader is None:
            raise ImportError("no loader")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except BaseException as error:  # SystemExit and the like are a refusal too
        if isinstance(error, KeyboardInterrupt):
            raise
        raise Refused(unloadable, name) from None


def takes(function, names: list[str]) -> bool:
    try:
        inspect.signature(function).bind(**{name: None for name in names})
        return True
    except (TypeError, ValueError):
        return False


def check_judge(path: Path):
    judge = load_module(path, "graph_compare_judge", "judge_unloadable")
    for name, kind in (("SYSTEM", str), ("MODEL", str)):
        if not isinstance(getattr(judge, name, None), kind):
            raise Refused("judge_interface", name)
    for name, params in (("first_json_object", ["text"]), ("labels_of", ["world"]),
                         ("judge_one", ["path", "q", "names", "kinds", "cwd"])):
        function = getattr(judge, name, None)
        if not callable(function) or not takes(function, params):
            raise Refused("judge_interface", name)
    mcp = path.resolve().parent.parent / "reader" / "mcp-none.json"
    if not mcp.is_file():
        raise Refused("judge_mcp_config_missing", "mcp-none.json")
    return judge, mcp


def check_scorer(path: Path):
    scorer = load_module(path, "graph_compare_scorer", "scorer_unloadable")
    function = getattr(scorer, "source_hit", None)
    if not callable(function) or not takes(function, ["expected", "cited", "answer"]):
        raise Refused("scorer_interface", "source_hit")
    return scorer


def read_toml(path: Path, reason: str) -> dict:
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        raise Refused(reason, "file") from None
    return data


def check_world(path: Path, judge) -> tuple[dict, dict]:
    world = read_toml(path, "world_malformed")
    for field, keys in (("entities", ("key", "name")), ("facts", ("id", "text"))):
        items = world.get(field)
        if not isinstance(items, list):
            raise Refused("world_malformed", field)
        for index, item in enumerate(items):
            if not isinstance(item, dict) or any(not isinstance(item.get(key), str) for key in keys):
                raise Refused("world_malformed", f"{field}[{index}]")
            if field == "facts" and "kind" in item and not isinstance(item["kind"], str):
                raise Refused("world_malformed", f"{field}[{index}].kind")
    try:
        result = judge.labels_of(world)
        names, kinds = result
        if not isinstance(names, dict) or not isinstance(kinds, dict):
            raise TypeError("shape")
    except Exception:
        raise Refused("labels_failed", "labels_of") from None
    return names, kinds


def check_set(path: Path, names: dict) -> list[dict]:
    data = read_toml(path, "set_malformed")
    questions = data.get("questions")
    if not isinstance(questions, list) or not questions:
        raise Refused("set_malformed", "questions")

    def strings(value) -> bool:
        return isinstance(value, list) and all(isinstance(item, str) for item in value)

    seen: set[str] = set()
    for index, q in enumerate(questions):
        if not isinstance(q, dict):
            raise Refused("set_malformed", f"#{index}")
        qid = q.get("id")
        if not isinstance(qid, str) or not qid:
            raise Refused("set_malformed", f"#{index}.id")
        if qid in seen:
            raise Refused("set_malformed", f"{qid}.id")
        seen.add(qid)
        for field in ("type", "category"):
            if not isinstance(q.get(field), str):
                raise Refused("set_malformed", f"{qid}.{field}")
        if not isinstance(q.get("text"), str) or not 1 <= len(q["text"]) <= 1000:
            raise Refused("set_malformed", f"{qid}.text")
        if not strings(q.get("must")):
            raise Refused("set_malformed", f"{qid}.must")
        for field in ("allowed", "must_not", "sources"):
            if field in q and not strings(q[field]):
                raise Refused("set_malformed", f"{qid}.{field}")
        if "trap" in q and not isinstance(q["trap"], str):
            raise Refused("set_malformed", f"{qid}.trap")
        if "expect" in q and q["expect"] != "not_assigned":
            raise Refused("set_malformed", f"{qid}.expect")
    for q in questions:
        for field in ("must", "allowed", "must_not"):
            if any(item not in names for item in q.get(field, [])):
                raise Refused("set_item_unknown", q["id"])
    return questions


def hash_corpus(corpus: Path) -> dict[str, str]:
    """content ID -> path relative to the corpus (posix)."""
    out: dict[str, str] = {}
    if not corpus.is_dir():
        return out
    for file in sorted(corpus.rglob("*")):
        if file.is_file():
            out["sha256:" + hashlib.sha256(file.read_bytes()).hexdigest()] = file.relative_to(corpus).as_posix()
    return out


def in_git_tree(out: Path) -> bool:
    here = Path(__file__).resolve().parent
    try:
        top = subprocess.run(["git", "-C", str(here), "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    if top.returncode != 0 or not top.stdout.strip():
        return False
    return out.resolve().is_relative_to(Path(top.stdout.strip()).resolve())


# -- the app --------------------------------------------------------------------------------------------------------------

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


def log_entry(line: str) -> dict | None:
    """One line of the server log as its JSON object, read from the line's first `{` (a line a parallel dev run prefixed, for
    example with a process name, still parses); `None` for a line with no `{` or whose text from it is not one JSON object."""
    start = line.find("{")
    if start < 0:
        return None
    try:
        entry = json.loads(line[start:])
    except ValueError:
        return None
    return entry if isinstance(entry, dict) else None


def log_cost(log: Path | None, operation_id: str) -> tuple[float, str]:
    if log is None:
        return 0.0, "none"
    for attempt in range(LOG_RETRIES):
        try:
            text = log.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        for line in reversed(text.splitlines()):
            entry = log_entry(line)
            if entry is None or entry.get("block") != "ANSWER_WRITTEN" or entry.get("operation_id") != operation_id:
                continue
            try:
                return float(entry["cost"]), "log"
            except (KeyError, TypeError, ValueError):
                return 0.0, "none"
        if attempt + 1 < LOG_RETRIES:
            time.sleep(LOG_PAUSE)
    return 0.0, "none"


def log_checkable_by_code(log: Path | None, operation_id: str) -> int | None:
    """`checkable_by_code` of the server log's `ANSWER_CHECKED` line of this answer; `None` with no log or no such line.
    Read after `log_cost` has waited for the answer's `ANSWER_WRITTEN`, which the child writes after `ANSWER_CHECKED`."""
    if log is None:
        return None
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in reversed(text.splitlines()):
        entry = log_entry(line)
        if entry is None or entry.get("block") != "ANSWER_CHECKED" or entry.get("operation_id") != operation_id:
            continue
        try:
            return int(entry["checkable_by_code"])
        except (KeyError, TypeError, ValueError):
            return None
    return None


# -- the answer as the judge reads it -------------------------------------------------------------------------------------

def answer_text(answer: dict) -> str:
    state = answer.get("state")
    missing = answer.get("missing") or ""
    if state == "rejected":
        return REJECTED_LINE
    parts = [s["text"] + "".join(f" [{n}]" for n in s.get("cites", [])) for s in answer.get("statements") or []]
    if missing:
        parts.append(missing)
    if state == "not_found" and not missing:
        return NOT_FOUND_LINE
    return " ".join(parts)


def cited_numbers(answer: dict) -> list[int]:
    out: list[int] = []
    for statement in answer.get("statements") or []:
        for n in statement.get("cites", []):
            if n not in out:
                out.append(n)
    return out


def cited_content(answer: dict, by_hash: dict[str, str]) -> tuple[list[str], list[str]]:
    passages = {p.get("n"): p for p in answer.get("passages") or []}
    ids: list[str] = []
    paths: list[str] = []
    for n in cited_numbers(answer):
        cid = (passages.get(n) or {}).get("contentId")
        if cid is None:
            continue
        if cid not in ids:
            ids.append(cid)
        path = by_hash.get(cid)
        if path is not None and path not in paths:
            paths.append(path)
    return ids, paths


def write_reader_file(path: Path, text: str, sources: list[str], cost: float, millis: int) -> None:
    inner = json.dumps({"answer": text, "context": [], "sources": sources}, separators=(",", ":"), ensure_ascii=False)
    line = json.dumps({"type": "result", "result": "```json\n" + inner + "\n```", "total_cost_usd": cost,
                       "duration_ms": millis}, separators=(",", ":"), ensure_ascii=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(line + "\n", encoding="utf-8")


# -- judge and trap -------------------------------------------------------------------------------------------------------

def read_judgement(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    present, extras = data.get("present"), data.get("extras")
    if not isinstance(present, list) or not all(isinstance(i, str) for i in present):
        return None
    if not isinstance(extras, list) or not all(isinstance(i, str) for i in extras):
        return None
    if data.get("abstained") is not None and not isinstance(data.get("abstained"), bool):
        return None
    if "abstained" not in data:
        return None
    cost = data.get("judge_cost_usd")
    if "judge_cost_usd" not in data or (cost is not None and (isinstance(cost, bool) or not isinstance(cost, (int, float)))):
        return None
    if not isinstance(data.get("judge_ok"), bool):
        return None
    return data


def judge_answer(judge, reader_file: Path, q: dict, names: dict, kinds: dict, cwd: Path, label: str):
    """(judgement or None when unread, cost). Raises Stop(4) when the judge's file is missing or malformed."""
    target = reader_file.with_suffix(".judge.json")
    cost = 0.0
    for attempt in range(2):
        if target.exists():
            target.unlink()
        try:
            judge.judge_one(reader_file, q, names, kinds, cwd)
        except Exception:
            pass  # the file's absence below is the failure
        data = read_judgement(target)
        if data is None:
            print(f"JUDGE_OUTPUT_REFUSED reason=judge_output_malformed detail={label}", file=sys.stderr)
            raise Stop(4, "judge_output_malformed")
        if isinstance(data.get("judge_cost_usd"), (int, float)):
            cost += float(data["judge_cost_usd"])
        if data["judge_ok"]:
            return data, cost
    return None, cost


def trap_call(args, judge, mcp: Path, q: dict, text: str) -> tuple[bool | None, float]:
    template = TRAP_PROMPT_RU if re.search("[Ѐ-ӿ]", judge.SYSTEM) else TRAP_PROMPT_EN
    prompt = template.format(question=q["text"], answer=text, trap=q["trap"])
    command = shlex.split(args.claude) + [
        "-p", prompt, "--model", judge.MODEL, "--system-prompt", judge.SYSTEM, "--tools", "", "--mcp-config", str(mcp),
        "--strict-mcp-config", "--setting-sources", "local", "--settings", '{"disableAllHooks": true}',
        "--no-session-persistence", "--output-format", "json"]
    try:
        done = subprocess.run(command, cwd=str(args.judge_cwd), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=TRAP_TIMEOUT)
        outer = json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None, 0.0
    if not isinstance(outer, dict):
        return None, 0.0
    cost = outer.get("total_cost_usd")
    cost = float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else 0.0
    result = outer.get("result")
    inner = judge.first_json_object(result) if isinstance(result, str) else None
    trapped = inner.get("trapped") if isinstance(inner, dict) else None
    return (trapped if isinstance(trapped, bool) else None), cost


# -- one question in one mode ---------------------------------------------------------------------------------------------

def shape_record(q: dict, mode: str, search_op: str | None) -> dict:
    return {"id": q["id"], "category": q["category"], "type": q["type"], "expect": q.get("expect"), "mode": mode, "searchOperationId": search_op,
            "operationId": None, "searchReused": None, "state": None, "reason": None, "statements": 0, "removed": 0,
            "removedMeaning": 0, "meaningCheck": None, "notNeeded": 0, "checkableByCode": None, "graphState": None, "factsSent": 0, "factsCited": 0,
            "statementsWithFacts": 0, "graphPassagesSent": 0, "graphPassagesCited": 0, "citedContentIds": [],
            "citedPaths": [], "seconds": None, "cost": 0.0, "costSource": "none", "present": None, "extras": None,
            "abstained": None, "judgeCost": 0.0, "trapped": None, "recall": None, "precision": None, "noise": None,
            "sourceHit": None, "pass": False, "fail": None, "http": None}


def fill_from_answer(record: dict, body: dict, answer: dict, by_hash: dict[str, str]) -> None:
    graph = answer.get("graph") or {}
    facts = graph.get("facts") or []
    cites = set(cited_numbers(answer))
    passages = answer.get("passages") or []
    record.update(
        operationId=body.get("operationId"), searchReused=body.get("searchReused"), state=answer.get("state"),
        reason=answer.get("reason"), statements=len(answer.get("statements") or []), removed=answer.get("removed", 0),
        removedMeaning=answer.get("removedMeaning", 0), meaningCheck=answer.get("meaningCheck"),
        notNeeded=sum(1 for s in answer.get("statements") or [] if s.get("check") == "not_needed"),
        graphState=graph.get("state"), factsSent=len(facts), factsCited=sum(1 for f in facts if f.get("cited")),
        statementsWithFacts=sum(1 for s in answer.get("statements") or [] if s.get("facts")),
        graphPassagesSent=sum(1 for p in passages if p.get("origin") == "graph"),
        graphPassagesCited=sum(1 for p in passages if p.get("origin") == "graph" and p.get("n") in cites))
    record["citedContentIds"], record["citedPaths"] = cited_content(answer, by_hash)


def score(record: dict, q: dict, judgement: dict, scorer, text: str) -> None:
    must, allowed, must_not = set(q["must"]), set(q.get("allowed", [])), set(q.get("must_not", []))
    present, extras = set(judgement["present"]), judgement["extras"]
    record.update(present=sorted(present), extras=list(extras), abstained=judgement["abstained"])
    record["recall"] = len(present & must) / len(must) if must else None
    denominator = len(present) + len(extras)
    record["precision"] = len(present & (must | allowed)) / denominator if denominator else None
    record["noise"] = len(present & must_not)
    if q.get("sources"):
        try:
            record["sourceHit"] = bool(scorer.source_hit(list(q["sources"]), list(record["citedPaths"]), text))
        except Exception:
            record["sourceHit"] = False


def decide(record: dict, q: dict) -> None:
    must_all = record["recall"] is None or record["recall"] == 1.0
    trapped = record["trapped"] is True
    abstained = record["abstained"] is True
    if record["fail"] in ("judge_unread", "trap_unread"):
        return
    if q["type"] == "unknown":
        ok = abstained and record["noise"] == 0 and not trapped
    elif q.get("expect") == "not_assigned":
        ok = (abstained or must_all) and record["noise"] == 0 and not trapped
    else:
        ok = must_all and record["noise"] == 0 and not trapped
    record["pass"] = ok
    if ok:
        return
    if trapped:
        record["fail"] = "trapped"
    elif record["noise"]:
        record["fail"] = "noise"
    elif q["type"] == "unknown":
        record["fail"] = "not_abstained"
    else:
        record["fail"] = "recall"


def judge_record(record, q, text, ctx, reader_file, modes_label) -> float:
    """Judge, trap and score one answered record. Returns the cost spent on judge and trap calls."""
    spent = 0.0
    judgement, cost = judge_answer(ctx["judge"], reader_file, q, ctx["names"], ctx["kinds"], ctx["args"].judge_cwd,
                                   modes_label)
    spent += cost
    record["judgeCost"] = cost
    if judgement is None:
        record["fail"] = "judge_unread"
        return spent
    score(record, q, judgement, ctx["scorer"], text)
    if q.get("trap"):
        trapped, trap_cost = trap_call(ctx["args"], ctx["judge"], ctx["mcp"], q, text)
        spent += trap_cost
        record["judgeCost"] += trap_cost
        record["trapped"] = trapped
        if trapped is None:
            record["fail"] = "trap_unread"
            return spent
    decide(record, q)
    return spent


def run_question(q: dict, index: int, ctx: dict) -> tuple[list[dict], float, float, bool]:
    """(records, product cost, judge cost, got a 200 answer)."""
    args = ctx["args"]
    fields = {"query": q["text"], "limit": 8, "unitsPerNote": 3}
    status, headers, body = post(args.server, "/notes/search", fields, ANSWER_TIMEOUT)
    search_op = headers.get("x-operation-id") if status == 200 else None
    if status == 200 and not search_op and isinstance(body, dict):
        search_op = body.get("operationId")
    records = []
    product = judge = 0.0
    ok_answer = False
    if status != 200 or not search_op:
        state = f"http_{status}" if status != 200 else "search_unread"
        for mode in MODES:
            record = shape_record(q, mode, None)
            record.update(state=state, fail=state, http=status)
            records.append(record)
        return records, product, judge, False
    order = MODES if index % 2 == 0 else MODES[::-1]
    pending = []
    for mode in order:
        record = shape_record(q, mode, search_op)
        started = time.monotonic()
        code, _, answer_body = post(args.server, "/notes/answer",
                                    {**fields, "searchOperationId": search_op, "graph": mode == "on"}, ANSWER_TIMEOUT)
        millis = int((time.monotonic() - started) * 1000)
        record.update(seconds=round(millis / 1000, 3), http=code)
        answer = answer_body.get("answer") if isinstance(answer_body, dict) else None
        if code != 200 or not isinstance(answer, dict) or not isinstance(answer.get("state"), str):
            state = f"http_{code}" if code != 200 else "bad_body"
            record.update(state=state, fail=state)
            pending.append((record, None, None, millis))
            continue
        ok_answer = True
        fill_from_answer(record, answer_body, answer, ctx["by_hash"])
        record["cost"], record["costSource"] = log_cost(args.server_log, str(answer_body.get("operationId")))
        record["checkableByCode"] = log_checkable_by_code(args.server_log, str(answer_body.get("operationId")))
        product += record["cost"]
        if answer["state"] not in JUDGED_STATES:
            record["fail"] = answer["state"]
            pending.append((record, None, None, millis))
            continue
        text = answer_text(answer)
        reader_file = args.out / mode / f"{q['id']}.jsonl"
        write_reader_file(reader_file, text, record["citedPaths"], record["cost"], millis)
        pending.append((record, text, reader_file, millis))
    for record, text, reader_file, _ in pending:
        if reader_file is not None:
            judge += judge_record(record, q, text, ctx, reader_file, f"{q['id']}/{record['mode']}")
        records.append(record)
    records.sort(key=lambda r: MODES.index(r["mode"]))
    return records, product, judge, ok_answer


# -- figures --------------------------------------------------------------------------------------------------------------

def mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def figures(records: list[dict]) -> dict:
    n = len(records)
    unknown = [r for r in records if r["type"] == "unknown"]
    others = [r for r in records if r["type"] != "unknown" and r["expect"] is None]
    seconds = [r["seconds"] for r in records if r["seconds"] is not None]
    with_sources = [r for r in records if r["sourceHit"] is not None]
    return {
        "n": n,
        "passRate": mean([1.0 if r["pass"] else 0.0 for r in records]),
        "meanRecall": mean([r["recall"] for r in records if r["recall"] is not None]),
        "meanPrecision": mean([r["precision"] for r in records if r["precision"] is not None]),
        "noiseTotal": sum(r["noise"] or 0 for r in records),
        "trapHits": sum(1 for r in records if r["trapped"] is True),
        "trapsUntagged": {"ids": [r["id"] for r in records if r["trapped"] is True and (r.get("notNeeded") or 0) > 0],
                          "count": sum(1 for r in records if r["trapped"] is True and (r.get("notNeeded") or 0) > 0)},
        "checkableByCode": sum(r["checkableByCode"] for r in records if r.get("checkableByCode") is not None),
        "rightDontKnow": {"right": sum(1 for r in unknown if r["abstained"] is True), "of": len(unknown)},
        "falseDontKnow": sum(1 for r in others if r["abstained"] is True),
        "sourceHitRate": mean([1.0 if r["sourceHit"] else 0.0 for r in with_sources]),
        "states": dict(Counter(r["state"] for r in records)),
        "removedByCitationCheck": sum((r["removed"] or 0) - (r["removedMeaning"] or 0) for r in records),
        "removedByMeaningCheck": sum(r["removedMeaning"] or 0 for r in records),
        "factsSent": sum(r["factsSent"] for r in records),
        "factsCited": sum(r["factsCited"] for r in records),
        "statementsWithFacts": sum(r["statementsWithFacts"] for r in records),
        "secondsMedian": statistics.median(seconds) if seconds else None,
        "secondsMax": max(seconds) if seconds else None,
        "costPerAnswer": mean([r["cost"] for r in records]),
        "judgeCost": sum(r["judgeCost"] for r in records),
    }


def short(records: list[dict]) -> dict:
    return {"n": len(records), "passRate": mean([1.0 if r["pass"] else 0.0 for r in records]),
            "meanRecall": mean([r["recall"] for r in records if r["recall"] is not None])}


def summarize(records: list[dict], ctx: dict, stopped: str | None, spend: dict, ran: int) -> dict:
    by_mode = {mode: [r for r in records if r["mode"] == mode] for mode in MODES}
    modes = {}
    for mode, rows in by_mode.items():
        fig = figures(rows)
        if mode == "off":  # the graph's own counters belong to the graph-on mode
            for key in ("factsSent", "factsCited", "statementsWithFacts"):
                fig.pop(key)
        modes[mode] = fig
    categories = sorted({r["category"] for r in records})
    types = sorted({r["type"] for r in records})
    per_category = {m: {c: short([r for r in by_mode[m] if r["category"] == c]) for c in categories} for m in MODES}
    per_type = {m: {t: short([r for r in by_mode[m] if r["type"] == t]) for t in types} for m in MODES}
    subsets = {name: {m: short([r for r in by_mode[m] if r["id"] in ids]) for m in MODES} for name, ids in SUBSETS.items()}
    better, worse, same = [], [], []
    off = {r["id"]: r for r in by_mode["off"]}
    for r in by_mode["on"]:
        if r["id"] not in off:
            continue
        def key(x):
            return (1 if x["pass"] else 0, x["recall"] if x["recall"] is not None else -1.0)
        a, b = key(off[r["id"]]), key(r)
        (better if b > a else worse if b < a else same).append(r["id"])
    return {"stopped": stopped, "layer": "synthetic", "questionsTotal": ctx["total"], "questionsRun": ran, "spend": spend,
            "modes": modes, "byCategory": per_category, "byType": per_type, "subsets": subsets,
            "pairwise": {"better": better, "worse": worse, "same": same,
                         "counts": {"better": len(better), "worse": len(worse), "same": len(same)}}}


def print_table(summary: dict) -> None:
    def cell(value):
        return "-" if value is None else (f"{value:.3f}" if isinstance(value, float) else str(value))
    rows = [("figure", "off", "on")]
    for key in ("n", "passRate", "meanRecall", "meanPrecision", "noiseTotal", "trapHits", "falseDontKnow", "sourceHitRate",
                "removedByCitationCheck", "removedByMeaningCheck", "checkableByCode", "secondsMedian", "secondsMax", "costPerAnswer", "judgeCost"):
        rows.append((key, cell(summary["modes"]["off"].get(key)), cell(summary["modes"]["on"].get(key))))
    for key in ("factsSent", "factsCited", "statementsWithFacts"):
        rows.append((key, "-", cell(summary["modes"]["on"].get(key))))
    for mode in MODES:
        rd = summary["modes"][mode]["rightDontKnow"]
        rows.append((f"rightDontKnow[{mode}]", f"{rd['right']}/{rd['of']}", ""))
    width = max(len(r[0]) for r in rows)
    for r in rows:
        print(f"{r[0]:<{width}}  {r[1]:>10}  {r[2]:>10}")
    for mode in MODES:
        untagged = summary["modes"][mode]["trapsUntagged"]
        print(f"trapsUntagged[{mode}]: {untagged['count']} {untagged['ids']}; "
              + ", ".join(f"{qid} " + ("trapped with an untagged statement kept" if qid in untagged["ids"] else "no")
                          for qid in TRAP_WATCH))
    counts = summary["pairwise"]["counts"]
    print(f"pairwise: better {counts['better']}, worse {counts['worse']}, same {counts['same']}")
    print(f"spend: {summary['spend']['total']:.4f} of {summary['spend']['maxSpend']}; stopped: {summary['stopped']}")


# -- main -----------------------------------------------------------------------------------------------------------------

def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--server", required=True)
    parser.add_argument("--set", required=True, type=Path, dest="set_file")
    parser.add_argument("--world", required=True, type=Path)
    parser.add_argument("--judge", required=True, type=Path)
    parser.add_argument("--scorer", required=True, type=Path)
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument("--server-log", type=Path, default=None)
    parser.add_argument("--judge-cwd", required=True, type=Path)
    parser.add_argument("--claude", default="claude")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--layer", required=True)
    parser.add_argument("--only", default=None)
    parser.add_argument("--max-spend", type=float, default=1.90)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    if args.layer != "synthetic":
        print("LAYER_REFUSED reason=layer_not_synthetic", file=sys.stderr)
        return 2
    try:
        judge, mcp = check_judge(args.judge)
        scorer = check_scorer(args.scorer)
        names, kinds = check_world(args.world, judge)
        questions = check_set(args.set_file, names)
        if args.only is not None:
            wanted = [i for i in args.only.split(",") if i]
            known = {q["id"] for q in questions}
            for item in wanted:
                if item not in known:
                    raise Refused("set_only_unknown", item)
            questions_run = [q for q in questions if q["id"] in set(wanted)]
        else:
            questions_run = questions
        by_hash = hash_corpus(args.corpus)
        if not by_hash:
            raise Refused("corpus_empty", "corpus")
        paths = set(by_hash.values())
        for q in questions:
            if any(source not in paths for source in q.get("sources", [])):
                raise Refused("source_not_in_corpus", q["id"])
        if in_git_tree(args.out):
            raise Refused("out_in_repository", "out")
    except Refused as refused:
        print(f"INPUT_REFUSED reason={refused.reason} detail={refused.detail}", file=sys.stderr)
        return 3

    args.out.mkdir(parents=True, exist_ok=True)
    args.judge_cwd.mkdir(parents=True, exist_ok=True)
    ctx = {"args": args, "judge": judge, "scorer": scorer, "mcp": mcp, "names": names, "kinds": kinds,
           "by_hash": by_hash, "total": len(questions_run)}
    records: list[dict] = []
    product = judge_spent = 0.0
    stopped = None
    code = 0
    ran = 0
    unavailable = 0
    started_questions = 0
    with open(args.out / "records.jsonl", "w", encoding="utf-8") as sink:
        for index, q in enumerate(questions_run):
            if started_questions:
                estimate = (product + judge_spent) / started_questions
                if product + judge_spent + estimate > args.max_spend:
                    print(f"SPEND_STOP before={q['id']} spent={product + judge_spent:.4f} max={args.max_spend}",
                          file=sys.stderr)
                    stopped, code = "max_spend", 5
                    break
            try:
                rows, p, j, got = run_question(q, index, ctx)
            except Stop as stop:
                stopped, code = stop.stopped, stop.code
                break
            started_questions += 1
            ran += 1
            product += p
            judge_spent += j
            for row in rows:
                records.append(row)
                sink.write(json.dumps(row, ensure_ascii=False) + "\n")
            sink.flush()
            unavailable = 0 if got else unavailable + 1
            if unavailable >= MAX_UNAVAILABLE:
                stopped, code = "server_unavailable", 6
                break
    spend = {"product": product, "judge": judge_spent, "total": product + judge_spent, "maxSpend": args.max_spend}
    summary = summarize(records, ctx, stopped, spend, ran)
    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print_table(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
