#!/usr/bin/env python3
"""Measure one way of using the graph in the answer, on a question set, through the running app (SPEC-105, "The measurement";
SPEC-106, Part 5).

Standard library only; every path is an argument. The `router` mode stays only to read and compare the saved runs of a server from before SPEC-326, whose records carry that label; against a server without a router it stops with exit 7 (`router_not_configured`), and the graph is measured with `narrow` (a SPEC-326 server reads it only for `graph: true`; sending no `graph` is the same as `off`). One mode per run, named with `--mode` (no mode runs unless named): `router`
sends no `graph` (the instance's router decides), `narrow` sends `graph: true`, `off` sends `graph: false`. For each question of
the set it makes one `POST /notes/search`, then one `POST /notes/answer` with the search's operation ID, writes the answer as a
reader file in the form the pilot's `judge.py` reads, has it judged, asks the trap question where the set names a trap, scores it
and writes `records.jsonl` and `summary.json` into `--out`. `--baseline DIR` (repeatable) reads a saved run's `records.jsonl` and
reports, per kind and overall, the new mode's pass rate and mean recall beside each old mode and the owner's bar: the new mode is
no worse than the better old mode on each kind. `--table-notes` names the corpus files that hold a table, so that the bar is also
read without the questions whose sources include one.

Exit codes: 0 every question ran; 2 `--layer` is not `synthetic` (or the command line is wrong: no mode, an unknown mode); 3 an
input differs from "The runner's inputs" (`INPUT_REFUSED reason=... detail=...` on stderr); 4 a judge's output file is missing or
malformed; 5 the spend stop; 6 three questions in a row got no `200` answer from the app; 7 router mode and an answer's
`graph_decided_by` is `not_configured`, the answer job is `not_configured` (`router_not_configured`; a missing log line is only `fail=log_missing`); router mode needs `--server-log`;
8 a search said its index is not complete (`index.complete` false) and stayed so for `--vectors-wait` seconds (default 600, at most
3,600; `vectors_pending`; `VECTORS_PENDING_STOP pending_notes=N pending_vectors=N waited_s=N` on stderr).

The index guard (SPEC-106, Amendment 3, Part R): no question is answered while the index is incomplete. Before the first answer the
runner searches again every 10 seconds up to `--vectors-wait`; later, a question whose search says incomplete gets a record marked
`vectorsPending: true` (no answer is asked) and the run stops with exit 8. Such a record is left out of every rate, recall and
pairwise list; the summary counts it apart. `--resume` with the same `--out` reads its `records.jsonl`, refuses
(`INPUT_REFUSED reason=resume_mismatch`) when the mode or the inputs differ (kept in `run.json`), asks only the questions with no
answered record, appends their records and writes `summary.json` over the whole file, the newest record of a question winning and
the spend already recorded counted. A question is answered when its newest record has an answer state, `failed`, `not_found` and
`wrong_language` included (results). Re-asked: `http_*` (transport or HTTP failure of the search or the answer), `search_unread`,
`bad_body` and `vectorsPending`.

Three record fields name identifiers and never text (SPEC-068, Amendment 2): `resultUnits`, the units of the search body in `rank`
order, each `<content ID>:<unit ID>` as the body gives them (`null` when no search body was read, or its notes cannot be read);
`passages`, the answer's `answer.passages` in `n` order, each `{n, contentId, unitId, origin}` (`null` when no answer was read:
an HTTP failure of the search or the answer, an unread search, a bad answer body, `vectors_pending`); `passagesSent`, whether
those passages reached the model: true when the answer's `ANSWER_WRITTEN` line in the server log has `requests` above 0, false
when it has 0 (the job gate), `null` when the log has no such line.
`--baseline-exclude IDS` gives the baseline comparison a second time without those questions.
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
VECTORS_PAUSE = 10        # seconds between two searches while the index is still being built
VECTORS_WAIT_MAX = 3600
MAX_UNAVAILABLE = 3

JUDGED_STATES = ("answered", "not_found", "rejected")
NOT_FOUND_LINE = "The notes found do not answer this question."
REJECTED_LINES = {
    "all_statements_removed": "No answer was shown: every statement failed the check against its sources.",
    "wrong_language": "No answer was shown: it came back in another language than the question.",
    "no_statements": "No answer was shown: the model wrote no statement.",
}
REJECTED_OTHER = "No answer was shown."
NEUTRAL_REJECTIONS = ("wrong_language", "no_statements")    # a failure of the answer, not judged
MODES = ("router", "narrow", "off")
GRAPH_OF = {"router": None, "narrow": True, "off": False}      # the request's `graph`; None: not sent
PURPOSES = ("route", "query", "check", "select", "retry")
COST_OF = {"route": "costRoute", "query": "costAnswer", "check": "costCheck", "select": "costSelect", "retry": "costRetry"}
GRAPH_OFF_STATES = (None, "off", "not_read")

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


def load_baselines(saved: list[Path], compare: list[Path] = ()) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    """(the saved runs, the runs shown beside them), each run's `records.jsonl` by its mode; a mode named by two runs is labelled
    with its folder's name. Only the saved runs make the owner's bar; a `--compare` run is shown and kept out of it."""
    runs: list[tuple[str, str, str, list[dict]]] = []
    for role, folders in (("saved", saved), ("compare", compare)):
        for folder in folders:
            try:
                lines = (folder / "records.jsonl").read_text(encoding="utf-8").splitlines()
                rows = [json.loads(line) for line in lines if line.strip()]
            except (OSError, ValueError, UnicodeDecodeError):
                raise Refused("baseline_unreadable", "records.jsonl") from None
            if not rows or any(not isinstance(r, dict) or not isinstance(r.get("mode"), str) or not isinstance(r.get("id"), str)
                               or not isinstance(r.get("type"), str) or not isinstance(r.get("pass"), bool) for r in rows):
                raise Refused("baseline_malformed", "records.jsonl")
            for mode in sorted({r["mode"] for r in rows}):
                runs.append((role, folder.name, mode, [r for r in rows if r["mode"] == mode]))
    taken = Counter(mode for _, _, mode, _ in runs)
    out: dict[str, dict] = {"saved": {}, "compare": {}}
    used: set[str] = set()
    for role, name, mode, rows in runs:
        label = mode if taken[mode] == 1 else f"{name}/{mode}"
        if label in used:          # the same folder name and mode in a saved run and a compared one: told apart by their option
            label = f"{label} ({role})"
        used.add(label)
        out[role][label] = rows
    return out["saved"], out["compare"]


def read_table_notes(value: str | None, paths: set[str]) -> set[str] | None:
    """The corpus files that hold a table: a file of paths, one a line, or a comma-separated list."""
    if value is None:
        return None
    candidate = Path(value)
    items = candidate.read_text(encoding="utf-8").splitlines() if candidate.is_file() else value.split(",")
    named = {item.strip() for item in items if item.strip()}
    for item in sorted(named):
        if item not in paths:
            raise Refused("table_note_not_in_corpus", item)
    return named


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


def log_checkable(log: Path | None, operation_id: str) -> int | None:
    """`checkable` (the statements and the `missing` sentence sent to the meaning check) of the server log's `ANSWER_CHECKED` line of this answer; `None` with no log or no such line.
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
            return int(entry["checkable"])
        except (KeyError, TypeError, ValueError):
            return None
    return None


def number(value) -> float | None:
    """A log figure: `-` and anything that is not a number have no value."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def count(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def log_details(log: Path | None, operation_id: str) -> dict:
    """What the server log says of one answer, by its operation ID: `written` (the last ANSWER_WRITTEN), `graph` (the last
    GRAPH_READ) and `calls` (every PROVIDER_CALL). Empty with no log. Read after `log_cost` has waited for ANSWER_WRITTEN, which
    the child writes last."""
    found: dict = {"written": None, "refused": None, "graph": None, "calls": []}
    if log is None:
        return found
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return found
    for line in text.splitlines():
        entry = log_entry(line)
        if entry is None or entry.get("operation_id") != operation_id:
            continue
        block = entry.get("block")
        if block == "ANSWER_WRITTEN":
            found["written"] = entry
        elif block == "ANSWER_REFUSED":
            found["refused"] = entry
        elif block == "GRAPH_READ":
            found["graph"] = entry
        elif block == "PROVIDER_CALL":
            found["calls"].append(entry)
    return found


def cost_split(details: dict) -> tuple[dict, dict]:
    """(the four costs of the answer, the calls logged with no cost figure per purpose). The answer's cost and the check's are
    the sums of their PROVIDER_CALL lines (the answer's own call is purpose `query` of the `answer` job; a hedge is a second
    line). The router's and the selection's are what the answer booked, `route_cost` of ANSWER_WRITTEN and `select_cost` of
    GRAPH_READ (a call with no figure is booked at its cap, which its line cannot say), else the sum of their lines. A call with
    `cost=-` adds nothing here and is counted."""
    costs = {key: 0.0 for key in COST_OF.values()}
    unknown = {purpose: 0 for purpose in PURPOSES}
    for call in details["calls"]:
        purpose = call.get("purpose")
        if purpose not in PURPOSES or (purpose == "query" and call.get("job") not in (None, "answer")):
            continue
        figure = number(call.get("cost"))
        if figure is None:
            unknown[purpose] += 1
        else:
            costs[COST_OF[purpose]] += figure
    for purpose, entry, field in (("route", details["written"], "route_cost"), ("select", details["graph"], "select_cost")):
        if entry is not None and number(entry.get(field)) is not None:
            costs[COST_OF[purpose]] = number(entry[field])
    return costs, unknown


def models_split(details: dict) -> dict:
    """The model ids the server used, per purpose, from the answer's PROVIDER_CALL lines (never from the runner's options): the
    model of that purpose's calls, a list when they differ, None when there was no call. The answer is purpose `query` of job
    `answer`."""
    found: dict[str, list[str]] = {purpose: [] for purpose in PURPOSES}
    for call in details["calls"]:
        purpose, model = call.get("purpose"), call.get("model")
        if purpose not in PURPOSES or (purpose == "query" and call.get("job") not in (None, "answer")):
            continue
        if isinstance(model, str) and model not in ("", "-") and model not in found[purpose]:
            found[purpose].append(model)
    return {name: (None if not found[purpose] else found[purpose][0] if len(found[purpose]) == 1 else found[purpose])
            for purpose, name in (("query", "answer"), ("check", "check"), ("route", "route"), ("select", "select"),
                                  ("retry", "retry"))}


# -- the answer as the judge reads it -------------------------------------------------------------------------------------

def answer_text(answer: dict) -> str:
    state = answer.get("state")
    missing = answer.get("missing") or ""
    if state == "rejected":
        return REJECTED_LINES.get(answer.get("reason"), REJECTED_OTHER)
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
            "removedMeaning": 0, "meaningCheck": None, "notNeeded": 0, "checkable": None, "graphState": None, "factsSent": 0, "factsCited": 0,
            "statementsWithFacts": 0, "route": None, "routeReason": None, "factsSelectedBy": None, "seedsPassage": None, "depth": None,
            "models": {"answer": None, "check": None, "route": None, "select": None, "retry": None},
            "costRetry": 0.0, "retried": False, "retrySkipped": None,
            "costRoute": 0.0, "costAnswer": 0.0, "costCheck": 0.0, "costSelect": 0.0, "noFigure": {}, "tableNote": None,
            "graphPassagesSent": 0, "graphPassagesCited": 0, "citedContentIds": [],
            "resultUnits": None, "passages": None, "passagesSent": None,
            "citedPaths": [], "seconds": None, "cost": 0.0, "costSource": "none", "present": None, "extras": None,
            "abstained": None, "judgeCost": 0.0, "trapped": None, "recall": None, "precision": None, "noise": None,
            "sourceHit": None, "pass": False, "fail": None, "http": None,
            "indexComplete": None, "vectorsPending": False, "pendingNotes": None, "pendingVectors": None}


def result_units(body) -> list[str] | None:
    """The search body's units in `rank` order, each `<content ID>:<unit ID>` as the body gives them; None when the body is not a
    search answer whose notes and units can be read (no text of any unit is kept)."""
    notes = body.get("notes") if isinstance(body, dict) else None
    if not isinstance(notes, list):
        return None
    found = []
    for note in notes:
        units = note.get("units") if isinstance(note, dict) else None
        if not isinstance(units, list) or not isinstance(note.get("contentId"), str):
            return None
        for unit in units:
            if not isinstance(unit, dict) or not isinstance(unit.get("unitId"), str) or type(unit.get("rank")) is not int:
                return None
            found.append((unit["rank"], f"{note['contentId']}:{unit['unitId']}"))
    return [entry for _, entry in sorted(found, key=lambda item: item[0])]


def passage_ids(answer: dict) -> list[dict]:
    """The answer's passages in `n` order with exactly `n`, `contentId`, `unitId` and `origin`, as the body gives them."""
    listed = [p for p in answer.get("passages") or [] if isinstance(p, dict)]
    listed.sort(key=lambda p: p["n"] if type(p.get("n")) is int else 10 ** 9)
    return [{key: p.get(key) for key in ("n", "contentId", "unitId", "origin")} for p in listed]


def fill_from_answer(record: dict, body: dict, answer: dict, by_hash: dict[str, str]) -> None:
    graph = answer.get("graph") or {}
    facts = graph.get("facts") or []
    cites = set(cited_numbers(answer))
    passages = answer.get("passages") or []
    record["passages"] = passage_ids(answer)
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


def index_state(body) -> tuple[bool | None, int | None, int | None]:
    """`index.complete`, `pendingNotes` and `pendingVectors` of a search response (None for what it does not say)."""
    index = body.get("index") if isinstance(body, dict) else None
    if not isinstance(index, dict):
        return None, None, None
    complete = index.get("complete")
    return (complete if isinstance(complete, bool) else None), count(index.get("pendingNotes")), count(index.get("pendingVectors"))


def search_guarded(ctx: dict, fields: dict):
    """One search; before the first answer of the run an incomplete index is waited out (a search every VECTORS_PAUSE seconds up to
    `--vectors-wait`). Returns (status, headers, body, waited seconds)."""
    args = ctx["args"]
    result = post(args.server, "/notes/search", fields, ANSWER_TIMEOUT)
    started = time.monotonic()
    waited = 0.0
    while not ctx["guarded"] and result[0] == 200 and index_state(result[2])[0] is False \
            and waited + VECTORS_PAUSE <= min(args.vectors_wait, VECTORS_WAIT_MAX):
        time.sleep(VECTORS_PAUSE)
        result = post(args.server, "/notes/search", fields, ANSWER_TIMEOUT)
        waited = time.monotonic() - started
    if result[0] == 200 and index_state(result[2])[0] is not False:
        ctx["guarded"] = True
    return (*result, waited)


def run_question(q: dict, index: int, ctx: dict) -> tuple[list[dict], float, float, bool]:
    """(records, product cost, judge cost, got a 200 answer). One record: the run's mode."""
    args = ctx["args"]
    mode = args.mode
    fields = {"query": q["text"], "limit": 8, "unitsPerNote": 3}
    status, headers, body, waited = search_guarded(ctx, fields)
    search_op = headers.get("x-operation-id") if status == 200 else None
    if status == 200 and not search_op and isinstance(body, dict):
        search_op = body.get("operationId")
    product = judge = 0.0
    record = shape_record(q, mode, search_op)
    if ctx["table_notes"] is not None:
        record["tableNote"] = any(source in ctx["table_notes"] for source in q.get("sources", []))
    if status != 200 or not search_op:
        state = f"http_{status}" if status != 200 else "search_unread"
        record.update(searchOperationId=None, state=state, fail=state, http=status)
        return [record], product, judge, False
    record["resultUnits"] = result_units(body)
    complete, pending_notes, pending_vectors = index_state(body)
    record.update(indexComplete=complete, pendingNotes=pending_notes, pendingVectors=pending_vectors)
    if complete is False:      # no answer on an index that is still being built
        record.update(vectorsPending=True, state="vectors_pending", fail="vectors_pending", http=status)
        ctx["waited_s"] = int(waited)
        return [record], product, judge, True
    request = {**fields, "searchOperationId": search_op}
    if GRAPH_OF[mode] is not None:
        request["graph"] = GRAPH_OF[mode]
    started = time.monotonic()
    code, _, answer_body = post(args.server, "/notes/answer", request, ANSWER_TIMEOUT)
    millis = int((time.monotonic() - started) * 1000)
    record.update(seconds=round(millis / 1000, 3), http=code)
    answer = answer_body.get("answer") if isinstance(answer_body, dict) else None
    if code != 200 or not isinstance(answer, dict) or not isinstance(answer.get("state"), str):
        state = f"http_{code}" if code != 200 else "bad_body"
        record.update(state=state, fail=state)
        return [record], product, judge, False
    fill_from_answer(record, answer_body, answer, ctx["by_hash"])
    operation = str(answer_body.get("operationId"))
    record["cost"], record["costSource"] = log_cost(args.server_log, operation)
    record["checkable"] = log_checkable(args.server_log, operation)
    details = log_details(args.server_log, operation)
    fill_from_log(record, details)
    product += record["cost"]
    if mode == "router" and (record["routeReason"] in ("not_configured", "default") or answer["state"] == "not_configured"):
        record["fail"] = "router_not_configured"      # no router (`default`: a SPEC-326 server has no router and reads the graph only for `graph: true`): nothing to measure
        return [record], product, judge, True
    if mode == "router" and details["written"] is None and details["refused"] is None \
            and answer["state"] not in ("no_passages", "refused", "search_not_ready"):
        record["fail"] = "log_missing"                # the log has not caught up (or has no line): not evidence of anything
        return [record], product, judge, True
    if answer["state"] not in JUDGED_STATES:
        record["fail"] = answer["state"]
        return [record], product, judge, True
    if answer["state"] == "rejected" and answer.get("reason") in NEUTRAL_REJECTIONS:
        record["fail"] = answer["reason"]         # a neutral line must never count as a right "don't know": not judged
        return [record], product, judge, True
    text = answer_text(answer)
    reader_file = args.out / mode / f"{q['id']}.jsonl"
    write_reader_file(reader_file, text, record["citedPaths"], record["cost"], millis)
    judge += judge_record(record, q, text, ctx, reader_file, f"{q['id']}/{mode}")
    return [record], product, judge, True


def route_of(mode: str, reason: str | None, written: dict | None, graph_state) -> str | None:
    """What was decided, not what the graph then said: `graph` or `search`. A request decides by its value (narrow: graph, off:
    search); the router's choice is the graph label of ANSWER_WRITTEN (`off` and `not_read` are search); a fallback, no router
    or no decision is search. With no log line to say, nothing."""
    if reason == "request":
        return "graph" if mode == "narrow" else "search"
    if reason is None:
        return None
    if reason == "router":
        label = (written or {}).get("graph")
        if isinstance(label, str) and label != "-":
            return "search" if label in ("off", "not_read") else "graph"
        return None if graph_state is None else "search" if graph_state in GRAPH_OFF_STATES else "graph"
    return "search"


def fill_from_log(record: dict, details: dict) -> None:
    """The router's fields and the cost split of one answer, from its lines of the server log."""
    written, graph = details["written"], details["graph"]
    said = written or details.get("refused")
    if said is not None:
        reason = said.get("graph_decided_by")
        record["routeReason"] = reason if isinstance(reason, str) and reason != "-" else None
    if written is not None:
        requests = written.get("requests")
        requests = count(requests) if type(requests) is not bool else None
        record["passagesSent"] = None if requests is None else requests > 0
    if said is not None:
        record["retried"] = str(said.get("retried")) == "1"
        skipped = said.get("retry_skipped")
        record["retrySkipped"] = skipped if isinstance(skipped, str) and skipped != "-" else None
    record["route"] = route_of(record["mode"], record["routeReason"], written, record["graphState"])
    if graph is not None:
        selected = graph.get("facts_selected_by")
        record["factsSelectedBy"] = selected if isinstance(selected, str) and selected != "-" else None
        record["seedsPassage"], record["depth"] = count(graph.get("seeds_passage")), count(graph.get("depth"))
    costs, unknown = cost_split(details)
    record.update(costs)
    record["models"] = models_split(details)
    record["noFigure"] = {purpose: n for purpose, n in unknown.items() if n}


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
        "checkable": sum(r["checkable"] for r in records if r.get("checkable") is not None),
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
        "routes": dict(Counter(r["route"] for r in records if r["route"] is not None)),
        "routeReasons": dict(Counter(r["routeReason"] for r in records if r["routeReason"] is not None)),
        "factsSelectedBy": dict(Counter(r["factsSelectedBy"] for r in records if r["factsSelectedBy"] is not None)),
        "graphAnswers": sum(1 for r in records if r["route"] == "graph"),
        "factsSentMax": max((r["factsSent"] for r in records), default=0),
        "seedsPassageMax": max((r["seedsPassage"] or 0 for r in records), default=0),
        "depthMax": max((r["depth"] or 0 for r in records), default=0),
        "costRetry": sum(r["costRetry"] for r in records), "retried": sum(1 for r in records if r["retried"]),
        "retriedPassedScript": sum(1 for r in records if r["retried"] and not (r["state"] == "rejected" and r["reason"] == "wrong_language")),
        "costRoute": sum(r["costRoute"] for r in records), "costAnswer": sum(r["costAnswer"] for r in records),
        "costCheck": sum(r["costCheck"] for r in records), "costSelect": sum(r["costSelect"] for r in records),
        "noFigure": {purpose: sum(r["noFigure"].get(purpose, 0) for r in records) for purpose in PURPOSES},
    }


def short(records: list[dict]) -> dict:
    return {"n": len(records), "passRate": mean([1.0 if r["pass"] else 0.0 for r in records]),
            "meanRecall": mean([r["recall"] for r in records if r["recall"] is not None])}


def gap(new, old) -> float | None:
    return None if new is None or old is None else new - old


def by_kind(rows: list[dict]) -> dict[str, list[dict]]:
    return {kind: [r for r in rows if r["type"] == kind] for kind in sorted({r["type"] for r in rows})}


def baseline_report(rows: list[dict], baselines: dict[str, list[dict]], compared: dict[str, list[dict]] | None = None) -> dict:
    """The new mode beside each old mode, per kind and overall, on the questions the new run covered, and the owner's bar: the
    new mode is no worse than the better old mode (by pass rate) on each kind. A kind an old mode has no record of is not
    compared with it."""
    ids = {r["id"] for r in rows}
    old = {label: [r for r in found if r.get("id") in ids] for label, found in {**baselines, **(compared or {})}.items()}

    def line(kind_rows: list[dict], kind: str | None) -> dict:
        new_short = short(kind_rows)
        kind_ids = {r["id"] for r in kind_rows}
        modes = {label: short([r for r in found if r.get("id") in kind_ids and (kind is None or r.get("type") == kind)])
                 for label, found in old.items()}
        modes = {label: figure for label, figure in modes.items() if figure["n"]}
        best = max((figure["passRate"] for label, figure in modes.items()
                    if label in baselines and figure["passRate"] is not None), default=None)    # only the saved runs make the bar
        difference = gap(new_short["passRate"], best)
        return {"new": new_short, "old": modes, "bestOldPassRate": best, "gap": difference,
                "recallGap": gap(new_short["meanRecall"], max((f["meanRecall"] for label, f in modes.items()
                                                                if label in baselines and f["meanRecall"] is not None), default=None)),
                "noWorse": None if difference is None else difference >= -1e-9}

    kinds = {kind: line(kind_rows, kind) for kind, kind_rows in by_kind(rows).items()}
    overall = line(rows, None)
    decided = [k["noWorse"] for k in kinds.values() if k["noWorse"] is not None]
    return {"compared": sorted(compared or {}), "byType": kinds, "overall": overall, "bar": {"noWorseOnEachKind": all(decided) if decided else None,
                                                         "kindsBelow": [kind for kind, k in kinds.items() if k["noWorse"] is False]}}


def table_report(rows: list[dict], baselines: dict[str, list[dict]], compared: dict | None = None) -> dict | None:
    """The bar on all questions and on those whose sources hold no table note; the kinds on which the two disagree are the
    confound the owner is told of. None when the table notes were not named."""
    if not any(r["tableNote"] is not None for r in rows):
        return None
    without = [r for r in rows if r["tableNote"] is False]
    everything, clean = baseline_report(rows, baselines, compared), baseline_report(without, baselines, compared)
    disagree = sorted(kind for kind in everything["byType"]
                      if everything["byType"][kind]["noWorse"] != clean["byType"].get(kind, {}).get("noWorse"))
    return {"questionsWithTableNote": sum(1 for r in rows if r["tableNote"]), "questions": len(rows),
            "all": everything["bar"], "withoutTableNotes": clean["bar"], "confoundKinds": disagree,
            "withoutTableNotesByType": {kind: k["noWorse"] for kind, k in clean["byType"].items()}}


def summarize(records: list[dict], ctx: dict, stopped: str | None, spend: dict, ran: int) -> dict:
    mode = ctx["args"].mode
    pending = [r for r in records if r.get("vectorsPending")]
    records = [r for r in records if not r.get("vectorsPending")]      # no answer, so in no rate, recall or pairwise list
    fig = figures(records)
    if mode == "off":    # the graph's own counters belong to the modes that may read it
        for key in ("factsSent", "factsCited", "statementsWithFacts"):
            fig.pop(key)
    categories = sorted({r["category"] for r in records})
    types = sorted({r["type"] for r in records})
    used: dict = {}
    for name in ("answer", "check", "route", "select", "retry"):
        ids = []
        for r in records:
            value = r["models"][name]
            for item in (value if isinstance(value, list) else [value]):
                if item is not None and item not in ids:
                    ids.append(item)
        used[name] = sorted(ids)
    summary = {"stopped": stopped, "modelNote": ctx["args"].model_note, "models": used, "layer": "synthetic", "mode": mode, "questionsTotal": ctx["total"], "questionsRun": len(records),
               "spend": spend, "modes": {mode: fig},
               "byCategory": {mode: {c: short([r for r in records if r["category"] == c]) for c in categories}},
               "byType": {mode: {t: short([r for r in records if r["type"] == t]) for t in types}},
               "subsets": {name: {mode: short([r for r in records if r["id"] in ids])} for name, ids in SUBSETS.items()}}
    reasons = Counter(r["reason"] or "-" for r in records if r["state"] == "rejected")
    summary["rejected"] = {"reasons": dict(reasons),
                           "note": "wrong_language and no_statements are failures, not judged; all_statements_removed is judged "
                                   "on the neutral line the judge reads, as before"}
    summary["vectorsPending"] = {"count": len(pending), "ids": [r["id"] for r in pending],
                                 "pendingNotes": max((r["pendingNotes"] or 0 for r in pending), default=0),
                                 "pendingVectors": max((r["pendingVectors"] or 0 for r in pending), default=0)}
    if ctx["baselines"] or ctx["compared"]:
        summary["baseline"] = baseline_report(records, ctx["baselines"], ctx["compared"])
        summary["tableNotes"] = table_report(records, ctx["baselines"], ctx["compared"])
        excluded = ctx["baseline_exclude"]
        if excluded:
            kept = [r for r in records if r["id"] not in excluded]
            summary["baselineWithout"] = {"excluded": sorted(excluded), "questions": len(kept),
                                          "report": baseline_report(kept, ctx["baselines"], ctx["compared"])}
    return summary


def print_table(summary: dict) -> None:
    def cell(value):
        return "-" if value is None else (f"{value:.3f}" if isinstance(value, float) else str(value))
    mode = summary["mode"]
    fig = summary["modes"][mode]
    if summary.get("modelNote"):
        print(f"model note: {summary['modelNote']}")
    rows = [("figure", mode)]
    for key in ("n", "passRate", "meanRecall", "meanPrecision", "noiseTotal", "trapHits", "falseDontKnow", "sourceHitRate",
                "removedByCitationCheck", "removedByMeaningCheck", "checkable", "secondsMedian", "secondsMax", "costPerAnswer",
                "judgeCost", "graphAnswers", "factsSent", "factsCited", "statementsWithFacts", "factsSentMax", "seedsPassageMax",
                "depthMax", "costRoute", "costAnswer", "costCheck", "costSelect", "costRetry", "retried", "retriedPassedScript"):
        if key in fig:
            rows.append((key, cell(fig.get(key))))
    rd = fig["rightDontKnow"]
    rows.append(("rightDontKnow", f"{rd['right']}/{rd['of']}"))
    width = max(len(r[0]) for r in rows)
    for r in rows:
        print(f"{r[0]:<{width}}  {r[1]:>10}")
    untagged = fig["trapsUntagged"]
    print(f"trapsUntagged[{mode}]: {untagged['count']} {untagged['ids']}; "
          + ", ".join(f"{qid} " + ("trapped with an untagged statement kept" if qid in untagged["ids"] else "no")
                      for qid in TRAP_WATCH))
    print(f"models used: {summary['models']}")
    if summary["rejected"]["reasons"]:
        print(f"rejected answers: {summary['rejected']['reasons']} ({summary['rejected']['note']})")
    print(f"routes: {fig['routes']}; reasons: {fig['routeReasons']}; facts selected by: {fig['factsSelectedBy']}")
    spend = summary["spend"]
    print(f"spend: {spend['total']:.4f} of {spend['maxSpend']} (route {spend['route']:.4f}, answer {spend['answer']:.4f}, "
          f"check {spend['check']:.4f}, select {spend['select']:.4f}, retry {spend['retry']:.4f}, judge {spend['judge']:.4f}); "
          f"calls with no cost figure: {spend['noFigure']}; stopped: {summary['stopped']}")
    waiting = summary.get("vectorsPending")
    if waiting and waiting["count"]:
        print(f"vectors pending (left out of every rate): {waiting['count']} {waiting['ids']}")
    reports = [("baseline", summary.get("baseline"))]
    without = summary.get("baselineWithout")
    if without:
        reports.append((f"baseline without {','.join(without['excluded'])}", without["report"]))
    for title, report in reports:
        if not report:
            continue
        print(f"{title} (pass rate, mean recall; gap = new pass rate minus the better saved mode's; shown beside, out of the bar: "
              f"{report['compared']}):")
        for kind, line in {**report["byType"], "overall": report["overall"]}.items():
            old = "; ".join(f"{label} {cell(f['passRate'])}/{cell(f['meanRecall'])}" for label, f in line["old"].items())
            verdict = "-" if line["noWorse"] is None else "yes" if line["noWorse"] else "NO"
            print(f"  {kind}: new {cell(line['new']['passRate'])}/{cell(line['new']['meanRecall'])} (n={line['new']['n']}); {old}; "
                  f"no worse: {verdict}, gap {cell(line['gap'])}")
        print(f"bar: no worse on each kind: {report['bar']['noWorseOnEachKind']}; below: {report['bar']['kindsBelow']}")
    tables = summary.get("tableNotes")
    if tables:
        print(f"table notes: {tables['questionsWithTableNote']} of {tables['questions']} questions; bar on all: "
              f"{tables['all']['noWorseOnEachKind']}, without table notes: {tables['withoutTableNotes']['noWorseOnEachKind']}; "
              f"confound on kinds: {tables['confoundKinds']}")


# -- resume ---------------------------------------------------------------------------------------------------------------

def run_fingerprint(args, questions: list[dict], by_hash: dict[str, str]) -> dict:
    """What a measurement was made of: its mode and the bytes of its inputs. `--resume` continues only a run with the same."""
    def digest(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    return {"mode": args.mode, "set": digest(args.set_file), "world": digest(args.world), "judge": digest(args.judge),
            "scorer": digest(args.scorer), "corpus": dict(sorted(by_hash.items())), "questions": [q["id"] for q in questions]}


def read_earlier(out: Path, fingerprint: dict) -> list[dict]:
    """The records of the run `--resume` continues; refused when the folder holds none or its run differs."""
    try:
        stored = json.loads((out / "run.json").read_text(encoding="utf-8"))
        lines = (out / "records.jsonl").read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines if line.strip()]
    except (OSError, ValueError):
        raise Refused("resume_mismatch", "no earlier run in out")
    if not isinstance(stored, dict) or not all(isinstance(r, dict) for r in records):
        raise Refused("resume_mismatch", "earlier run unreadable")
    if stored.get("mode") != fingerprint["mode"]:
        raise Refused("resume_mismatch", f"mode {stored.get('mode')} is not {fingerprint['mode']}")
    differing = sorted(key for key in fingerprint if stored.get(key) != fingerprint[key])
    if differing:
        raise Refused("resume_mismatch", "inputs differ: " + ",".join(differing))
    return records


NO_ANSWER_STATES = ("search_unread", "bad_body", "vectors_pending")


def has_answer(record: dict) -> bool:
    """Whether the child gave an answer state (a result, `failed`, `not_found` and `wrong_language` included). Transport and HTTP
    failures (`http_*`), an unread search and a search that found the index incomplete are no answer: `--resume` asks them again."""
    state = record.get("state")
    return not (record.get("vectorsPending") or not isinstance(state, str) or state.startswith("http_") or state in NO_ANSWER_STATES)


def settle(records: list[dict]) -> list[dict]:
    """One record per question: the newest wins (a question asked again replaces its earlier no-answer record)."""
    chosen: dict[str, dict] = {}
    for r in records:
        chosen.pop(r["id"], None)
        chosen[r["id"]] = r
    return list(chosen.values())


# -- main -----------------------------------------------------------------------------------------------------------------

def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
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
    parser.add_argument("--model-note", default=None)
    parser.add_argument("--mode", required=True, choices=MODES)
    parser.add_argument("--baseline", action="append", default=[], type=Path)
    parser.add_argument("--compare", action="append", default=[], type=Path)
    parser.add_argument("--table-notes", default=None)
    parser.add_argument("--max-spend", type=float, default=1.90)
    parser.add_argument("--vectors-wait", type=float, default=600)
    parser.add_argument("--baseline-exclude", default=None)
    parser.add_argument("--resume", action="store_true")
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
        table_notes = read_table_notes(args.table_notes, paths)
        baselines, compared = load_baselines(args.baseline, args.compare)
        if args.mode == "router" and args.server_log is None:
            raise Refused("router_needs_server_log", "server-log")
        if in_git_tree(args.out):
            raise Refused("out_in_repository", "out")
        if args.vectors_wait < 0:
            raise Refused("vectors_wait_invalid", str(args.vectors_wait))
        excluded = set()
        if args.baseline_exclude is not None:
            excluded = {i for i in args.baseline_exclude.split(",") if i}
            for item in sorted(excluded):
                if item not in {q["id"] for q in questions}:
                    raise Refused("baseline_exclude_unknown", item)
        fingerprint = run_fingerprint(args, questions, by_hash)
        earlier: list[dict] = []
        if args.resume:
            earlier = read_earlier(args.out, fingerprint)
    except Refused as refused:
        print(f"INPUT_REFUSED reason={refused.reason} detail={refused.detail}", file=sys.stderr)
        return 3

    args.out.mkdir(parents=True, exist_ok=True)
    args.judge_cwd.mkdir(parents=True, exist_ok=True)
    ctx = {"args": args, "judge": judge, "scorer": scorer, "mcp": mcp, "names": names, "kinds": kinds,
           "by_hash": by_hash, "total": len(questions_run), "table_notes": table_notes, "baselines": baselines,
           "compared": compared, "guarded": False, "waited_s": 0, "baseline_exclude": excluded}
    records: list[dict] = list(earlier)
    answered = {r["id"] for r in settle(earlier) if has_answer(r)}
    questions_run = [q for q in questions_run if q["id"] not in answered]
    ctx["total"] = len(questions_run)
    product = sum(r["cost"] or 0 for r in earlier)
    judge_spent = sum(r["judgeCost"] or 0 for r in earlier)
    stopped = None
    code = 0
    ran = 0
    unavailable = 0
    started_questions = len(answered)
    if not args.resume:
        (args.out / "run.json").write_text(json.dumps(fingerprint, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with open(args.out / "records.jsonl", "a" if args.resume else "w", encoding="utf-8") as sink:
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
            if rows[0].get("vectorsPending"):
                print(f"VECTORS_PENDING_STOP pending_notes={rows[0]['pendingNotes']} pending_vectors={rows[0]['pendingVectors']} "
                      f"waited_s={ctx['waited_s']}", file=sys.stderr)
                stopped, code = "vectors_pending", 8
                break
            if args.mode == "router" and rows[0]["fail"] == "router_not_configured":
                print(f"ROUTER_STOP reason=router_not_configured before={q['id']}", file=sys.stderr)
                stopped, code = "router_not_configured", 7
                break
            unavailable = 0 if got else unavailable + 1
            if unavailable >= MAX_UNAVAILABLE:
                stopped, code = "server_unavailable", 6
                break
    final = settle(records)
    spend = {"product": product, "judge": judge_spent, "total": product + judge_spent, "maxSpend": args.max_spend,
             "route": sum(r["costRoute"] for r in final), "answer": sum(r["costAnswer"] for r in final),
             "check": sum(r["costCheck"] for r in final), "select": sum(r["costSelect"] for r in final),
             "retry": sum(r["costRetry"] for r in final),
             "noFigure": {purpose: sum(r["noFigure"].get(purpose, 0) for r in final) for purpose in PURPOSES}}
    summary = summarize(final, ctx, stopped, spend, len(final))
    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print_table(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
