"""The measurement runner (`scenarios/graph_compare.py`, SPEC-105 "The measurement", SPEC-106 Part 5), loaded by path.

Everything it reads is built here at run time, from invented data, in a temporary folder: a set of three questions, a world, a
judge and a scorer with the declared interface, a corpus of three files, a fake `claude` command and a fake app on loopback.
No model is called and nothing leaves the machine.
"""
import importlib.util
import json
import re
import stat
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

RUNNER = Path(__file__).resolve().parent.parent / "scenarios" / "graph_compare.py"

JUDGE = '''
import json
import re
from pathlib import Path

SYSTEM = "You judge answers."
MODEL = "judge-model"


def first_json_object(text):
    start = text.find("{")
    if start < 0:
        return None
    try:
        return json.JSONDecoder().raw_decode(text[start:])[0]
    except ValueError:
        return None


def labels_of(world):
    names = {e["key"]: e["name"] for e in world["entities"]}
    names.update({f["id"]: f["text"] for f in world["facts"]})
    return names, {f["id"]: f.get("kind") for f in world["facts"]}


def judge_one(path, q, names, kinds, cwd):
    here = Path(__file__).parent
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("{") and '"type":"result"' in line]
    outer = json.loads(lines[-1])
    body = json.loads(re.findall(r"```json\\s*(\\{.*?\\})\\s*```", outer["result"], re.S)[-1])
    key = q["id"] + "/" + path.parent.name
    log = here / "judge_calls.jsonl"
    seen = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    count = sum(1 for call in seen if call["key"] == key)
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"key": key, "answer": body["answer"], "context": body["context"], "sources": body["sources"],
                                 "cwd": str(cwd), "q": q}, ensure_ascii=False) + "\\n")
    unknown = q["type"] == "unknown"
    entry = {"present": [] if unknown else list(q["must"]), "extras": [], "abstained": unknown, "judge_cost_usd": 0.01,
             "judge_ok": True}
    plan = json.loads((here / "plan.json").read_text())
    chosen = plan.get(key)
    if isinstance(chosen, list):
        chosen = chosen[min(count, len(chosen) - 1)]
    if chosen == "skip":
        return "", ""
    if chosen == "no_present":
        entry.pop("present")
    elif isinstance(chosen, dict):
        entry.update(chosen)
    path.with_suffix(".judge.json").write_text(json.dumps(entry), encoding="utf-8")
    return "", ""
'''

SCORER = '''
def source_hit(expected, cited, answer):
    return set(expected) <= set(cited)
'''

FAKE_CLAUDE = '''#!{python}
import json
import sys
from pathlib import Path

here = Path(__file__).parent
with open(here / "claude_calls.jsonl", "a") as handle:
    handle.write(json.dumps(sys.argv[1:]) + "\\n")
mode = (here / "claude_mode.txt").read_text().strip() if (here / "claude_mode.txt").exists() else "normal"
prompt = sys.argv[sys.argv.index("-p") + 1]
if mode == "garbage":
    print("not json")
elif mode == "nobool":
    print(json.dumps({{"result": "{{\\"trapped\\": \\"maybe\\"}}", "total_cost_usd": 0.02}}))
else:
    print(json.dumps({{"result": json.dumps({{"trapped": "WRONG" in prompt}}), "total_cost_usd": 0.02}}))
'''

CORPUS = {"a.md": "Alpha note.\n", "b.md": "Beta note.\n", "sub/c.md": "Gamma note.\n"}


def load_runner():
    spec = importlib.util.spec_from_file_location("graph_compare_under_test", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.LOG_PAUSE = 0
    return module


@pytest.fixture(scope="module")
def runner():
    return load_runner()


def toml_value(value):
    return json.dumps(value, ensure_ascii=False)


def toml_set(questions):
    out = ['today = "2026-11-09"\n']
    for q in questions:
        out.append("\n[[questions]]\n")
        out.extend(f"{key} = {toml_value(value)}\n" for key, value in q.items())
    return "".join(out)


QUESTIONS = [
    {"id": "C1", "type": "lookup", "category": "people", "text": "Question C1?", "must": ["e1", "f1"], "allowed": ["e2"],
     "sources": ["a.md"], "trap": "reads proposed as approved"},
    {"id": "C6", "type": "task", "category": "tasks", "text": "Question C6?", "must": ["e2"], "must_not": ["e3"],
     "expect": "not_assigned", "trap": "invents an assignee"},
    {"id": "M1", "type": "unknown", "category": "other", "text": "Question M1?", "must": []},
]

WORLD = (
    '[[entities]]\nkey = "e1"\nname = "Alpha"\n\n[[entities]]\nkey = "e2"\nname = "Beta"\n\n'
    '[[entities]]\nkey = "e3"\nname = "Gamma"\n\n'
    '[[facts]]\nid = "f1"\ntext = "Alpha did it"\nkind = "decision"\n\n[[facts]]\nid = "f2"\ntext = "Beta did it"\n\n'
    '[[facts]]\nid = "f3"\ntext = "Gamma did it"\n'
)


def meaning(state="done"):
    return {"state": state, "version": "c1", "checkable": 1, "supported": 1, "overstated": 0, "contradicted": 0,
            "unsupported": 0, "unchecked": 0}


class Stand:
    def __init__(self, root: Path, runner):
        self.root, self.runner = root, runner
        self.calls = []                 # (route, body) in arrival order
        self.lock = threading.Lock()
        self.answer_counter = 0
        self.search_status = 200
        self.answer_failures = 0        # the first N answer requests get 503
        self.answer_overrides = {}      # (qid, mode) -> answer dict or ("state", ...)
        self.log_cost = {}              # (qid, mode) -> text of cost= in the log; default "0.0100"
        self.refused_by = "not_decided"  # the graph_decided_by of the ANSWER_REFUSED line
        self.refused_line = False       # with `skip_log`, still write the ANSWER_REFUSED line
        self.retries = {}               # qid -> (retried, retry_skipped, cost text of the retry call or None, whether it is called)
        self.skip_log = False           # write no ANSWER_WRITTEN line
        self.search_notes = []          # the `notes` the search returns (SPEC-068 Amendment 2)
        self.search_unread = False      # the search answers 200 without an operation ID
        self.requests_logged = 1        # `requests` of the ANSWER_WRITTEN line
        self.search_index = []          # the `index` of the next searches, in turn: (complete, pendingNotes, pendingVectors); then complete
        self.models = {}                # purpose -> model id logged on the PROVIDER_CALL line
        self.decided_override = None    # a `graph_decided_by` the fake server logs whatever the mode (SPEC-326: `default`)
        self.router_configured = True   # without a router the answer's `graph_decided_by` is `not_configured`
        self.router_graph = set()       # the questions the router sends to the graph
        self.provider_costs = {}        # (qid, purpose) -> text of cost= of that PROVIDER_CALL line; default per purpose
        self.log_path = root / "server.log"
        self.log_path.write_text('{"operation_id": "S-0", "cost": "9.9", "block": "QUERY_ANSWERED"}\n')
        pilot = root / "pilot"
        (pilot / "round").mkdir(parents=True)
        (pilot / "reader").mkdir()
        (pilot / "reader" / "mcp-none.json").write_text("{}")
        self.judge = pilot / "round" / "judge.py"
        self.judge.write_text(JUDGE)
        self.scorer = pilot / "round" / "score.py"
        self.scorer.write_text(SCORER)
        self.plan = pilot / "round" / "plan.json"
        self.plan.write_text("{}")
        self.world = root / "world.toml"
        self.world.write_text(WORLD)
        self.set_file = root / "questions.toml"
        self.set_file.write_text(toml_set(QUESTIONS))
        self.corpus = root / "corpus"
        for name, text in CORPUS.items():
            (self.corpus / name).parent.mkdir(parents=True, exist_ok=True)
            (self.corpus / name).write_text(text)
        self.hash = {name: self.content_id(name) for name in CORPUS}
        self.claude = root / "bin" / "claude"
        self.claude.parent.mkdir()
        self.claude.write_text(FAKE_CLAUDE.format(python=sys.executable))
        self.claude.chmod(self.claude.stat().st_mode | stat.S_IXUSR)
        self.out_root = root / "out"
        self.judge_cwd = root / "judge-cwd"
        self.server = self.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def content_id(self, name):
        import hashlib
        return "sha256:" + hashlib.sha256((self.corpus / name).read_bytes()).hexdigest()

    # -- the fake app ---------------------------------------------------------------------------------------------------

    def default_answer(self, qid, graph):
        h = self.hash
        search = [{"n": 1, "contentId": h["a.md"], "origin": "search"}, {"n": 2, "contentId": h["b.md"], "origin": "search"}]
        off_graph = {"state": "off", "facts": []}
        if qid == "C1" and not graph:
            return {"state": "answered", "statements": [{"text": "Alpha did it.", "cites": [1, 2], "facts": [], "check": "supported"}],
                    "missing": None, "removed": 3, "removedMeaning": 1, "meaningCheck": meaning(), "passages": search,
                    "graph": off_graph}
        if qid == "C1":
            passages = [{"n": 1, "contentId": h["a.md"], "origin": "search"}, {"n": 2, "contentId": h["b.md"], "origin": "graph"},
                        {"n": 3, "contentId": h["sub/c.md"], "origin": "graph"}]
            return {"state": "answered",
                    "statements": [{"text": "Alpha did WRONG things — Привет.", "cites": [2, 1], "facts": [1], "check": "supported"},
                                   {"text": "Second.", "cites": [2], "facts": [], "check": "not_needed"}],
                    "missing": "", "removed": 3, "removedMeaning": 1, "meaningCheck": meaning(), "passages": passages,
                    "graph": {"state": "used", "facts": [{"n": 1, "cited": True}, {"n": 2, "cited": False}]}}
        if qid == "C6":
            return {"state": "not_found", "statements": [], "missing": "Not assigned yet.", "removed": 0, "removedMeaning": 0,
                    "meaningCheck": meaning("not_run"), "passages": search,
                    "graph": {"state": "used" if graph else "off", "facts": []}}
        return {"state": "not_found", "statements": [], "missing": None, "removed": 0, "removedMeaning": 0,
                "meaningCheck": meaning("not_run"), "passages": search,
                "graph": {"state": "none_found" if graph else "off", "facts": []}}

    def start(self):
        stand = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body, headers=()):
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                for key, value in headers:
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                with stand.lock:
                    stand.calls.append((self.path, body))
                    stand.answer_counter += 1
                    number = stand.answer_counter
                    if self.path == "/notes/search":
                        if stand.search_status != 200:
                            return self.reply(stand.search_status, {"error": "x"})
                        complete, notes, vectors = stand.search_index.pop(0) if stand.search_index else (True, 0, 0)
                        return self.reply(200, {"notes": stand.search_notes, "index": {"complete": complete, "pendingNotes": notes, "pendingVectors": vectors}},
                                          [] if stand.search_unread else [("x-operation-id", f"S-{number}")])
                    failing = stand.answer_failures > 0
                    stand.answer_failures -= 1 if failing else 0
                if failing:
                    return self.reply(503, {"error": "down"})
                qid = re.search(r"Question (\w+)\?", body["query"]).group(1)
                mode = "router" if "graph" not in body else "narrow" if body["graph"] else "off"
                graph = body["graph"] if "graph" in body else qid in stand.router_graph and stand.router_configured
                answer = stand.answer_overrides.get((qid, mode)) or stand.default_answer(qid, graph)
                operation_id = f"A-{number}"
                cost = stand.log_cost.get((qid, mode), "0.0100")
                decided = "request" if mode != "router" else "router" if stand.router_configured else "not_configured"
                decided = stand.decided_override or decided
                with open(stand.log_path, "a") as handle:
                    planned = [("query", "answer", "0.0060"), ("check", "answer", "0.0020")]
                    if mode == "router" and stand.router_configured:
                        planned.insert(0, ("route", "route", "0.0002"))
                    if graph:
                        planned.append(("select", "rerank", "0.0003"))
                    retry = stand.retries.get(qid)
                    if retry and retry[3]:
                        planned.append(("retry", "answer", retry[2]))
                    for purpose, job, figure in planned:
                        text = stand.provider_costs.get((qid, purpose), figure)
                        handle.write("2|app-server | " + json.dumps({"source": "python", "operation_id": operation_id, "block": "PROVIDER_CALL",
                                                                     "job": job, "purpose": purpose, "cost": text,
                                                                     "model": stand.models.get(purpose, "invented-model")}) + "\n")
                    handle.write(json.dumps({"source": "python", "operation_id": f"A-0{number}", "block": "PROVIDER_CALL", "job": "answer",
                                             "purpose": "query", "cost": "5"}) + "\n")       # a decoy: another operation
                    handle.write(json.dumps({"source": "python", "operation_id": operation_id, "block": "PROVIDER_CALL", "job": "embed",
                                             "purpose": "query", "cost": "7"}) + "\n")       # a search call of the same ID: not the answer's
                    if graph:
                        handle.write(json.dumps({"source": "python", "operation_id": operation_id, "block": "GRAPH_READ",
                                                 "facts_selected_by": "rerank", "seeds_passage": "0", "depth": "1",
                                                 "select_cost": "0.0003"}) + "\n")
                    handle.write("not json at all ANSWER_WRITTEN\n")
                    handle.write('dev-run | {"block": "ANSWER_WRITTEN", "operation_id": "' + operation_id + '", "cost": "bad"\n')
                    handle.write(json.dumps({"source": "python", "operation_id": f"A-0{number}", "cost": "0.5",
                                             "block": "ANSWER_WRITTEN"}) + "\n")
                    if not stand.skip_log or stand.refused_line:
                        handle.write(json.dumps({"source": "python", "operation_id": operation_id, "cost": "9",
                                                 "graph_decided_by": stand.refused_by, "block": "ANSWER_REFUSED"}) + "\n")
                    if qid == "C1":         # the child logs the check before the answer's line; a decoy line has another ID
                        handle.write(json.dumps({"source": "python", "operation_id": f"A-0{number}", "checkable": "9",
                                                 "block": "ANSWER_CHECKED"}) + "\n")
                        handle.write("2|app-server | " + json.dumps({"source": "python", "operation_id": operation_id,
                                                                     "checkable": "2" if graph else "1",
                                                                     "block": "ANSWER_CHECKED"}) + "\n")
                    if not stand.skip_log:
                      handle.write("2|app-server | " + json.dumps({"source": "python", "operation_id": operation_id, "graph": "used" if graph else "off",
                                                                 "cost": str(cost), "requests": stand.requests_logged, "graph_decided_by": decided,
                                                                 "route_cost": "0.0002" if mode == "router" else "-",
                                                                 **({"retried": stand.retries[qid][0], "retry_skipped": stand.retries[qid][1] or "-"}
                                                                    if qid in stand.retries else {}),
                                                                 "block": "ANSWER_WRITTEN"}) + "\n")
                return self.reply(200, {"operationId": operation_id, "searchOperationId": body["searchOperationId"],
                                        "searchReused": True, "answer": answer})

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    # -- running the runner ---------------------------------------------------------------------------------------------

    def out_of(self, mode="narrow"):
        return self.out_root / mode

    def argv(self, mode="narrow", **overrides):
        values = {"--server": self.url, "--set": self.set_file, "--world": self.world, "--judge": self.judge,
                  "--scorer": self.scorer, "--corpus": self.corpus, "--server-log": self.log_path,
                  "--judge-cwd": self.judge_cwd, "--claude": self.claude, "--out": self.out_of(mode), "--layer": "synthetic",
                  "--mode": mode}
        values.update(overrides)
        out = []
        for key, value in values.items():
            if value is not None:
                out += [key, str(value)]
        return out

    def run(self, capsys, *extra, mode="narrow", **overrides):
        code = self.runner.main(self.argv(mode, **overrides) + list(extra))
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    def records(self, mode="narrow"):
        return [json.loads(line) for line in (self.out_of(mode) / "records.jsonl").read_text().splitlines()]

    def summary(self, mode="narrow"):
        return json.loads((self.out_of(mode) / "summary.json").read_text())

    def claude_calls(self):
        path = self.claude.parent / "claude_calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def judge_calls(self):
        path = self.plan.parent / "judge_calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def set_plan(self, plan):
        self.plan.write_text(json.dumps(plan))

    def write_set(self, questions):
        self.set_file.write_text(toml_set(questions))

    def answers(self):
        return [b for r, b in self.calls if r == "/notes/answer"]

    def searches(self):
        return [b for r, b in self.calls if r == "/notes/search"]


@pytest.fixture
def stand(tmp_path, runner):
    s = Stand(tmp_path, runner)
    yield s
    s.server.shutdown()
    s.server.server_close()


def by_key(records):
    return {(r["id"], r["mode"]): r for r in records}


# -- the full run ---------------------------------------------------------------------------------------------------------

def reader_body(stand, mode, qid):
    outer = json.loads((stand.out_of(mode) / mode / f"{qid}.jsonl").read_text())
    return json.loads(re.findall(r"```json\s*(\{.*?\})\s*```", outer["result"], re.S)[-1])


def test_full_run_records_summary_and_files(stand, capsys):
    stand.set_plan({"C6/narrow": {"present": ["e3"], "abstained": True}, "M1/narrow": {"abstained": False}})
    code, out, err = stand.run(capsys)
    assert code == 0, err
    records = stand.records()
    assert len(records) == 3 and {r["mode"] for r in records} == {"narrow"}
    rec = {r["id"]: r for r in records}

    # Every field the specification lists for a record is there.
    required = {"id", "category", "type", "mode", "searchOperationId", "operationId", "searchReused", "state", "reason",
                "statements", "removed", "removedMeaning", "meaningCheck", "notNeeded", "checkable", "graphState", "factsSent", "factsCited",
                "graphPassagesSent", "graphPassagesCited", "citedContentIds", "citedPaths", "seconds", "cost", "costSource",
                "present", "extras", "abstained", "judgeCost", "trapped", "recall", "precision", "noise", "sourceHit", "pass",
                "fail", "route", "routeReason", "factsSelectedBy", "seedsPassage", "depth", "costRoute", "costAnswer", "costCheck",
                "costSelect"}
    for r in records:
        assert required <= set(r)
        assert r["searchReused"] is True and r["searchOperationId"].startswith("S-")

    # The search is made once per question and the one answer carries its operation ID and the request fields.
    searches = [b for route, b in stand.calls if route == "/notes/search"]
    assert [b["query"] for b in searches] == ["Question C1?", "Question C6?", "Question M1?"]
    assert all(b == {"query": b["query"], "limit": 8, "unitsPerNote": 3} for b in searches)
    answers = stand.answers()
    assert len(answers) == 3
    for b in answers:
        assert set(b) == {"query", "limit", "unitsPerNote", "searchOperationId", "graph"}
        assert b["limit"] == 8 and b["unitsPerNote"] == 3 and b["graph"] is True
    assert [b["query"] for b in answers] == ["Question C1?", "Question C6?", "Question M1?"]

    # Reader files: one compact line in the judge's form, with the paths of the cited passages in cite order.
    lines = (stand.out_of() / "narrow" / "C1.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and lines[0].startswith("{") and '"type":"result"' in lines[0]
    outer = json.loads(lines[0])
    assert lines[0] == json.dumps(outer, separators=(",", ":"), ensure_ascii=False)
    assert set(outer) == {"type", "result", "total_cost_usd", "duration_ms"}
    assert outer["total_cost_usd"] == 0.01 and isinstance(outer["duration_ms"], int)
    assert reader_body(stand, "narrow", "C1") == {"answer": "Alpha did WRONG things — Привет. [2] [1] Second. [2]",
                                                  "context": [], "sources": ["b.md", "a.md"]}
    assert reader_body(stand, "narrow", "C6")["answer"] == "Not assigned yet."          # not_found: the missing text
    m1 = reader_body(stand, "narrow", "M1")
    assert m1["answer"] == "The notes found do not answer this question." and m1["sources"] == []   # else the fixed line
    # The judge read each file through its own rule, was called with the set's entry and the given working folder.
    calls = stand.judge_calls()
    assert len(calls) == 3 and all(c["cwd"] == str(stand.judge_cwd) for c in calls)
    first = next(c for c in calls if c["key"] == "C1/narrow")
    assert first["q"]["id"] == "C1" and first["q"]["must"] == ["e1", "f1"] and first["context"] == []
    for qid in ("C1", "C6", "M1"):
        assert (stand.out_of() / "narrow" / f"{qid}.judge.json").is_file()

    # Records: ids from the answer, cited IDs and paths in cite order, counters.
    c1 = rec["C1"]
    assert c1["citedPaths"] == ["b.md", "a.md"] and c1["citedContentIds"] == [stand.hash["b.md"], stand.hash["a.md"]]
    assert c1["factsSent"] == 2 and c1["factsCited"] == 1 and c1["statementsWithFacts"] == 1
    assert c1["graphPassagesSent"] == 2 and c1["graphPassagesCited"] == 1 and c1["graphState"] == "used"
    assert c1["statements"] == 2 and c1["removed"] == 3 and c1["removedMeaning"] == 1
    assert c1["meaningCheck"]["version"] == "c1" and c1["operationId"].startswith("A-")
    assert c1["cost"] == 0.01 and c1["costSource"] == "log" and (c1["notNeeded"], rec["C6"]["notNeeded"]) == (1, 0)
    assert c1["checkable"] == 2 and rec["C6"]["checkable"] is None and c1["seconds"] >= 0

    # The trap call: once for C1 and C6 (they carry a trap), none for M1; the judge's command line, in the given cwd.
    traps = stand.claude_calls()
    assert len(traps) == 2
    argv = traps[0]
    assert argv[0] == "-p" and argv[2:4] == ["--model", "judge-model"] and argv[4:6] == ["--system-prompt", "You judge answers."]
    assert argv[6:8] == ["--tools", ""] and argv[8] == "--mcp-config" and argv[9].endswith("reader/mcp-none.json")
    assert argv[10:] == ["--strict-mcp-config", "--setting-sources", "local", "--settings", '{"disableAllHooks": true}',
                         "--no-session-persistence", "--output-format", "json"]
    assert "reads proposed as approved" in "".join(t[1] for t in traps) and "Question C1?" in "".join(t[1] for t in traps)
    assert c1["trapped"] is True and rec["M1"]["trapped"] is None

    # Scoring: C1 is trapped; C6 abstains but names a must-not item (noise); an unknown question passes only when it abstains.
    assert c1["pass"] is False and c1["fail"] == "trapped"
    assert c1["recall"] == 1.0 and c1["precision"] == 1.0 and c1["noise"] == 0 and c1["sourceHit"] is True
    assert rec["C6"]["fail"] == "noise" and rec["C6"]["sourceHit"] is None
    assert rec["M1"]["fail"] == "not_abstained" and rec["M1"]["recall"] is None and rec["M1"]["precision"] is None
    assert c1["judgeCost"] == pytest.approx(0.03)

    summary = stand.summary()
    assert summary["stopped"] is None and summary["questionsRun"] == 3 and summary["mode"] == "narrow"
    assert summary["spend"]["product"] == pytest.approx(0.03) and summary["spend"]["judge"] == pytest.approx(0.07)
    assert summary["spend"]["total"] == pytest.approx(0.10)
    assert set(summary["modes"]) == {"narrow"}
    fig = summary["modes"]["narrow"]
    assert fig["n"] == 3 and fig["passRate"] == 0.0 and fig["meanRecall"] == pytest.approx(0.5)
    assert fig["meanPrecision"] == pytest.approx(0.5) and fig["noiseTotal"] == 1 and fig["trapHits"] == 1
    assert fig["trapsUntagged"] == {"ids": ["C1"], "count": 1} and fig["checkable"] == 2
    assert fig["rightDontKnow"] == {"right": 0, "of": 1} and fig["falseDontKnow"] == 0 and fig["sourceHitRate"] == 1.0
    assert fig["states"] == {"answered": 1, "not_found": 2}
    assert fig["removedByCitationCheck"] == 2 and fig["removedByMeaningCheck"] == 1
    assert fig["factsSent"] == 2 and fig["factsCited"] == 1 and fig["statementsWithFacts"] == 1
    assert fig["judgeCost"] == pytest.approx(0.07) and fig["costPerAnswer"] == pytest.approx(0.01)
    assert fig["secondsMedian"] is not None and fig["secondsMax"] >= fig["secondsMedian"]
    assert set(summary["byCategory"]["narrow"]) == {"people", "tasks", "other"}
    assert set(summary["byType"]["narrow"]) == {"lookup", "task", "unknown"}
    assert summary["byCategory"]["narrow"]["people"] == {"n": 1, "passRate": 0.0, "meanRecall": 1.0}
    assert summary["subsets"]["needs_graph"]["narrow"]["n"] == 1 and summary["subsets"]["tests_check"]["narrow"]["n"] == 1
    assert "baseline" not in summary and "pairwise" not in summary
    assert "passRate" in out and "trapsUntagged[narrow]: 1 ['C1']" in out and "spend:" in out


# -- one named mode per run -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("mode, sent", [("router", None), ("narrow", True), ("off", False)])
def test_each_mode_sends_its_graph_to_the_answer(stand, capsys, mode, sent):
    code, _, err = stand.run(capsys, "--only", "C1,M1", mode=mode)
    assert code == 0, err
    answers = stand.answers()
    assert len(answers) == 2
    for body in answers:
        assert ("graph" in body) is (sent is not None)
        if sent is not None:
            assert body["graph"] is sent
        assert set(body) - {"graph"} == {"query", "limit", "unitsPerNote", "searchOperationId"}
    assert {r["mode"] for r in stand.records(mode)} == {mode} and stand.summary(mode)["mode"] == mode
    assert (stand.out_of(mode) / mode / "C1.jsonl").is_file() and not any(
        (stand.out_root / other).exists() for other in ("router", "narrow", "off") if other != mode)


def test_no_mode_is_a_usage_error_and_nothing_is_asked_or_run(stand, capsys):
    argv = [a for a in stand.argv("narrow")]
    index = argv.index("--mode")
    del argv[index:index + 2]
    with pytest.raises(SystemExit) as caught:
        stand.runner.main(argv)
    assert caught.value.code == 2 and "--mode" in capsys.readouterr().err
    with pytest.raises(SystemExit) as caught:
        stand.runner.main(stand.argv("on"))
    assert caught.value.code == 2
    assert_nothing_called(stand)


def test_router_mode_stops_when_the_answer_says_no_router_is_configured(stand, capsys):
    stand.router_configured = False
    code, _, err = stand.run(capsys, mode="router")
    assert code == 7 and "router_not_configured" in err
    records = stand.records("router")
    assert len(records) == 1 and records[0]["fail"] == "router_not_configured" and records[0]["routeReason"] == "not_configured"
    assert stand.summary("router")["stopped"] == "router_not_configured"
    assert stand.judge_calls() == [] and stand.claude_calls() == []
    assert [b["query"] for r, b in stand.calls if r == "/notes/search"] == ["Question C1?"]
    # the same log in narrow or off mode is not a stop: the request decided
    code, _, _ = stand.run(capsys, mode="off")
    assert code == 0


def test_router_mode_needs_the_server_log_and_stops_only_on_evidence_of_no_router(stand, capsys):
    refused(stand, capsys, "router_needs_server_log", mode="router", **{"--server-log": None})
    # a log that has not caught up: no answer line and no refusal line is not evidence; the records say so and the run goes on
    stand.log_path.write_text("")
    stand.skip_log = True
    code, _, err = stand.run(capsys, mode="router")
    assert code == 0, err
    assert [r["fail"] for r in stand.records("router")] == ["log_missing"] * 3 and stand.summary("router")["stopped"] is None
    assert stand.judge_calls() == []
    # the answer job itself is not configured
    stand.skip_log = False
    stand.answer_overrides[("C1", "router")] = {"state": "not_configured", "statements": [], "missing": None, "removed": 0,
                                                "passages": [], "graph": {"state": "off", "facts": []}}
    code, _, err = stand.run(capsys, mode="router")
    assert code == 7 and stand.records("router")[0]["fail"] == "router_not_configured" and stand.judge_calls() == []
    # the refusal line says there is no router
    stand.answer_overrides.clear()
    stand.skip_log, stand.refused_line, stand.refused_by = True, True, "not_configured"
    code, _, err = stand.run(capsys, mode="router")
    assert code == 7 and stand.records("router")[0]["routeReason"] == "not_configured"


@pytest.mark.parametrize("state, refused_line", [("no_passages", False), ("refused", False), ("search_not_ready", False),
                                                 ("refused", True), ("answered", True)])
def test_a_refusal_with_no_answer_line_is_not_a_missing_router(stand, capsys, state, refused_line):
    """The child writes ANSWER_REFUSED, not ANSWER_WRITTEN, for no_passages and for refusals such as the day cap."""
    stand.skip_log, stand.refused_line = True, refused_line
    for qid in ("C1", "C6", "M1"):
        stand.answer_overrides[(qid, "router")] = {"state": state, "reason": "daily_cap_reached", "statements": [], "missing": None,
                                                   "removed": 0, "passages": [], "graph": {"state": "off", "facts": []}}
    code, _, err = stand.run(capsys, mode="router")
    assert code == 0, err
    assert [r["fail"] for r in stand.records("router")] == [state] * 3 if state != "answered" else True
    assert stand.summary("router")["stopped"] is None and len(stand.records("router")) == 3


def test_route_is_what_was_decided_not_what_the_graph_then_said(stand, capsys):
    stand.router_graph = {"C1"}
    stand.answer_overrides[("C1", "router")] = {**stand.default_answer("C1", True), "graph": {"state": "none_found", "facts": []}}
    stand.run(capsys, mode="router", **{"--only": "C1,C6"})
    rec = {r["id"]: r for r in stand.records("router")}
    assert (rec["C1"]["route"], rec["C1"]["graphState"]) == ("graph", "none_found")      # the router chose the graph; it found nothing
    assert (rec["C6"]["route"], rec["C6"]["graphState"]) == ("search", "off")
    stand.run(capsys, mode="narrow", **{"--only": "C6"})
    stand.answer_overrides[("C6", "narrow")] = {**stand.default_answer("C6", True), "graph": {"state": "none_found", "facts": []}}
    stand.run(capsys, mode="narrow", **{"--only": "C6"})
    assert stand.records("narrow")[0]["route"] == "graph"
    stand.run(capsys, mode="off", **{"--only": "C6"})
    assert stand.records("off")[0]["route"] == "search" and stand.records("off")[0]["graphState"] == "off"


def test_router_records_say_what_was_chosen_and_why_and_what_each_part_cost(stand, capsys):
    stand.router_graph = {"C1"}
    code, out, err = stand.run(capsys, mode="router")
    assert code == 0, err
    rec = {r["id"]: r for r in stand.records("router")}
    graph, search = rec["C1"], rec["C6"]
    assert (graph["route"], graph["routeReason"], graph["graphState"]) == ("graph", "router", "used")
    assert (graph["factsSelectedBy"], graph["seedsPassage"], graph["depth"]) == ("rerank", 0, 1)
    assert (graph["costRoute"], graph["costAnswer"], graph["costCheck"], graph["costSelect"]) == pytest.approx((0.0002, 0.006, 0.002, 0.0003))
    assert (search["route"], search["routeReason"], search["graphState"]) == ("search", "router", "off")
    assert search["factsSelectedBy"] is None and search["seedsPassage"] is None and search["costSelect"] == 0.0
    assert search["costRoute"] == pytest.approx(0.0002) and search["costAnswer"] == pytest.approx(0.006)   # the embed call of the same ID is not the answer's
    summary = stand.summary("router")
    spend = summary["spend"]
    assert (spend["route"], spend["answer"], spend["check"], spend["select"]) == pytest.approx((0.0006, 0.018, 0.006, 0.0003))
    assert summary["modes"]["router"]["routes"] == {"graph": 1, "search": 2}
    assert summary["modes"]["router"]["routeReasons"] == {"router": 3} and summary["modes"]["router"]["factsSelectedBy"] == {"rerank": 1}
    assert summary["modes"]["router"]["seedsPassageMax"] == 0 and summary["modes"]["router"]["depthMax"] == 1
    assert "routes:" in out and "route 0.0006" in out and "select 0.0003" in out


def test_explicit_modes_say_the_request_decided(stand, capsys):
    stand.run(capsys, mode="narrow", **{"--only": "C1"})
    stand.run(capsys, mode="off", **{"--only": "C1"})
    assert stand.records("narrow")[0]["routeReason"] == "request" and stand.records("off")[0]["routeReason"] == "request"
    assert stand.records("narrow")[0]["route"] == "graph" and stand.records("off")[0]["route"] == "search"
    assert stand.records("off")[0]["costRoute"] == 0.0 and stand.records("off")[0]["factsSelectedBy"] is None


def test_calls_with_no_cost_figure_are_counted_per_purpose_and_add_nothing(stand, capsys):
    stand.router_graph = {"C1"}
    stand.provider_costs.update({("C1", "route"): "-", ("C1", "select"): "-", ("C6", "check"): "-", ("C6", "route"): "-"})
    code, out, err = stand.run(capsys, mode="router")
    assert code == 0, err
    rec = {r["id"]: r for r in stand.records("router")}
    assert rec["C1"]["noFigure"] == {"route": 1, "select": 1} and rec["C6"]["noFigure"] == {"route": 1, "check": 1}
    assert rec["C1"]["costSelect"] == pytest.approx(0.0003)      # the GRAPH_READ line's figure stands in for the select call's
    assert rec["C1"]["costRoute"] == pytest.approx(0.0002) and rec["C6"]["costCheck"] == 0.0
    spend = stand.summary("router")["spend"]
    assert spend["noFigure"] == {"route": 2, "query": 0, "check": 1, "select": 1, "retry": 0}
    assert "calls with no cost figure: {'route': 2, 'query': 0, 'check': 1, 'select': 1, 'retry': 0}" in out


def test_a_rejected_answer_is_read_by_the_judge_as_the_line_of_its_reason_and_two_reasons_are_failures(stand, capsys, runner):
    def rejected(reason):
        return {"state": "rejected", "reason": reason, "statements": [], "missing": None, "removed": 2, "passages": [],
                "graph": {"state": "used", "facts": []}}

    stand.answer_overrides[("C1", "narrow")] = rejected("all_statements_removed")
    stand.answer_overrides[("C6", "narrow")] = rejected("wrong_language")
    stand.answer_overrides[("M1", "narrow")] = rejected("no_statements")
    code, out, err = stand.run(capsys)
    assert code == 0, err
    # judged on its line, as before
    assert reader_body(stand, "narrow", "C1")["answer"] == "No answer was shown: every statement failed the check against its sources."
    # a failure of the answer, never judged: the neutral line cannot count as a right "don't know" (M1 is an unknown question)
    rec = {r["id"]: r for r in stand.records()}
    assert (rec["C6"]["fail"], rec["C6"]["pass"], rec["C6"]["present"]) == ("wrong_language", False, None)
    assert (rec["M1"]["fail"], rec["M1"]["pass"], rec["M1"]["abstained"]) == ("no_statements", False, None)
    assert not (stand.out_of() / "narrow" / "C6.jsonl").exists() and not (stand.out_of() / "narrow" / "M1.jsonl").exists()
    assert {c["key"] for c in stand.judge_calls()} == {"C1/narrow"}
    rejected_summary = stand.summary()["rejected"]
    assert rejected_summary["reasons"] == {"all_statements_removed": 1, "wrong_language": 1, "no_statements": 1}
    assert "all_statements_removed is judged" in rejected_summary["note"] and "rejected answers:" in out
    assert runner.answer_text(rejected("wrong_language")) == "No answer was shown: it came back in another language than the question."
    assert runner.answer_text(rejected("no_statements")) == "No answer was shown: the model wrote no statement."
    assert runner.answer_text(rejected("something_new")) == "No answer was shown."
    assert runner.answer_text({"state": "rejected"}) == "No answer was shown."


def test_only_runs_just_those_questions_in_the_given_order_of_the_set(stand, capsys):
    code, _, err = stand.run(capsys, "--only", "C6,M1")
    assert code == 0, err
    assert [b["query"] for b in stand.answers()] == ["Question C6?", "Question M1?"]
    assert len(stand.records()) == 2 and stand.summary()["questionsTotal"] == 2


def test_states_not_judged(stand, capsys):
    stand.answer_overrides[("C6", "narrow")] = {"state": "not_configured", "statements": [], "missing": None, "removed": 0,
                                                "passages": [], "graph": {"state": "off", "facts": []}}
    code, _, err = stand.run(capsys)
    assert code == 0, err
    rec = {r["id"]: r for r in stand.records()}
    assert rec["C6"]["state"] == "not_configured" and rec["C6"]["fail"] == "not_configured"
    assert rec["C6"]["pass"] is False and rec["C6"]["present"] is None
    assert not (stand.out_of() / "narrow" / "C6.jsonl").exists()
    assert {c["key"] for c in stand.judge_calls()} == {"C1/narrow", "M1/narrow"}
    assert stand.summary()["modes"]["narrow"]["states"]["not_configured"] == 1


def test_cost_without_log_line_or_log(stand, capsys):
    stand.log_cost[("M1", "narrow")] = "-"
    stand.run(capsys)
    rec = {r["id"]: r for r in stand.records()}
    assert rec["M1"]["cost"] == 0.0 and rec["M1"]["costSource"] == "none" and rec["C1"]["costSource"] == "log"
    code, _, err = stand.run(capsys, **{"--server-log": None})
    assert code == 0, err
    assert {r["costSource"] for r in stand.records()} == {"none"} and stand.summary()["spend"]["product"] == 0.0
    assert {r["checkable"] for r in stand.records()} == {None} and stand.summary()["modes"]["narrow"]["checkable"] == 0
    assert {r["routeReason"] for r in stand.records()} == {None} and {r["costAnswer"] for r in stand.records()} == {0.0}


def test_the_server_log_is_read_from_a_lines_first_brace(runner, tmp_path):
    log = tmp_path / "server.log"
    log.write_text("\n".join([
        "invented-process | " + json.dumps({"block": "ANSWER_WRITTEN", "operation_id": "OP-9", "cost": "0.25"}),
        "[2026-12-14 10:00:00] app-server: " + json.dumps({"block": "ANSWER_CHECKED", "operation_id": "OP-9", "checkable": 3}),
        "pre{fix " + json.dumps({"block": "ANSWER_CHECKED", "operation_id": "OP-8", "checkable": 5}),    # from its first `{`: no object
        "ANSWER_WRITTEN operation_id=OP-9 cost=7 without any brace",
        "dev | {not an object ANSWER_WRITTEN OP-9",
        "dev | [1, 2, 3]",
        ""]), encoding="utf-8")
    assert runner.log_entry("no brace at all") is None and runner.log_entry("x | [1]") is None and runner.log_entry("x | {oops") is None
    assert runner.log_entry('process-1 | {"block": "A", "n": 1} ') == {"block": "A", "n": 1}
    assert runner.log_cost(log, "OP-9") == (0.25, "log")
    assert runner.log_checkable(log, "OP-9") == 3 and runner.log_checkable(log, "OP-8") is None


def test_the_models_are_those_the_server_logged_per_purpose(stand, capsys, runner, tmp_path):
    stand.router_graph = {"C1"}
    stand.models = {"query": "deepseek/deepseek-v4.1-flash-1214", "route": "deepseek/deepseek-v4.1-flash-1214"}
    code, out, err = stand.run(capsys, mode="router")
    assert code == 0, err
    rec = {r["id"]: r for r in stand.records("router")}
    assert rec["C1"]["models"] == {"answer": "deepseek/deepseek-v4.1-flash-1214", "check": "invented-model",
                                   "route": "deepseek/deepseek-v4.1-flash-1214", "select": "invented-model", "retry": None}
    assert rec["C6"]["models"]["select"] is None
    assert stand.summary("router")["models"] == {"answer": ["deepseek/deepseek-v4.1-flash-1214"], "check": ["invented-model"],
                                                  "route": ["deepseek/deepseek-v4.1-flash-1214"], "select": ["invented-model"], "retry": []}
    assert "models used:" in out
    calls = [{"purpose": "query", "job": "answer", "model": "a"}, {"purpose": "query", "job": "answer", "model": "b"},
             {"purpose": "query", "job": "embed", "model": "e"}, {"purpose": "check", "job": "answer"}]
    assert runner.models_split({"calls": calls}) == {"answer": ["a", "b"], "check": None, "route": None, "select": None, "retry": None}


def test_a_model_note_is_kept_in_the_summary_and_printed_first_without_touching_the_models(stand, capsys):
    note = "Go deepseek-v4.1-flash, version unconfirmed"
    code, out, err = stand.run(capsys, "--model-note", note, "--only", "C1")
    assert code == 0, err
    assert out.splitlines()[0] == f"model note: {note}" and "models used:" in out
    assert stand.summary()["modelNote"] == note and stand.records()[0]["models"]["answer"] == "invented-model"
    code, out, err = stand.run(capsys, "--only", "C1")
    assert stand.summary()["modelNote"] is None and "model note" not in out


def test_a_retry_is_costed_counted_and_named_per_record_and_in_the_summary(stand, capsys):
    stand.models = {"retry": "retry-model"}
    stand.retries = {"C1": ("1", None, "0.0040", True), "C6": ("0", "not_wrong_language", None, False), "M1": ("1", None, "-", True)}
    stand.answer_overrides[("M1", "narrow")] = {"state": "rejected", "reason": "wrong_language", "statements": [], "missing": None,
                                                "removed": 0, "passages": [], "graph": {"state": "off", "facts": []}}
    code, out, err = stand.run(capsys)
    assert code == 0, err
    rec = {r["id"]: r for r in stand.records()}
    assert (rec["C1"]["retried"], rec["C1"]["retrySkipped"], rec["C1"]["costRetry"], rec["C1"]["models"]["retry"]) == (
        True, None, pytest.approx(0.004), "retry-model")
    assert (rec["C6"]["retried"], rec["C6"]["retrySkipped"], rec["C6"]["costRetry"], rec["C6"]["models"]["retry"]) == (
        False, "not_wrong_language", 0.0, None)
    assert rec["M1"]["retried"] is True and rec["M1"]["costRetry"] == 0.0 and rec["M1"]["noFigure"] == {"retry": 1}
    assert rec["C1"]["costAnswer"] == pytest.approx(0.006)          # the retry is not the answer's own call
    summary = stand.summary()
    assert summary["spend"]["retry"] == pytest.approx(0.004) and summary["spend"]["noFigure"]["retry"] == 1
    fig = summary["modes"]["narrow"]
    assert (fig["costRetry"], fig["retried"], fig["retriedPassedScript"]) == (pytest.approx(0.004), 2, 1)   # M1 stayed wrong_language
    assert summary["models"]["retry"] == ["retry-model"] and "retry 0.0040" in out


def test_the_cost_split_comes_from_the_provider_calls_of_the_operation(runner, tmp_path):
    def line(block, operation, **fields):
        return "app | " + json.dumps({"block": block, "operation_id": operation, **fields})

    log = tmp_path / "server.log"
    log.write_text("\n".join([
        line("PROVIDER_CALL", "OP-1", job="route", purpose="route", cost="0.0002"),
        line("PROVIDER_CALL", "OP-1", job="answer", purpose="query", cost="0.0040"),
        line("PROVIDER_CALL", "OP-1", job="answer", purpose="query", cost="0.0040"),      # a hedge: a second request, paid
        line("PROVIDER_CALL", "OP-1", job="answer", purpose="check", cost="-"),
        line("PROVIDER_CALL", "OP-1", job="rerank", purpose="select", cost="-"),
        line("PROVIDER_CALL", "OP-1", job="embed", purpose="query", cost="9"),
        line("PROVIDER_CALL", "OP-2", job="answer", purpose="query", cost="9"),
        line("GRAPH_READ", "OP-1", select_cost="0.0010", facts_selected_by="code_timeout", seeds_passage="0", depth="1"),
        line("ANSWER_WRITTEN", "OP-1", cost="0.0100", route_cost="0.0002", graph_decided_by="router"), ""]), encoding="utf-8")
    details = runner.log_details(log, "OP-1")
    costs, unknown = runner.cost_split(details)
    assert costs == pytest.approx({"costRoute": 0.0002, "costAnswer": 0.008, "costCheck": 0.0, "costSelect": 0.0010, "costRetry": 0.0})
    assert unknown == {"route": 0, "query": 0, "check": 1, "select": 1, "retry": 0}
    assert runner.log_details(None, "OP-1") == {"written": None, "refused": None, "graph": None, "calls": []}
    assert runner.log_details(log, "OP-3")["written"] is None


# -- the baseline and the owner's bar -----------------------------------------------------------------------------------------

def old_rows(mode, passes, recall=1.0):
    types = {"C1": "lookup", "C6": "task", "M1": "unknown"}
    return [{"id": qid, "type": types[qid], "category": "x", "mode": mode, "pass": qid in passes, "recall": recall if qid != "M1" else None}
            for qid in ("C1", "C6", "M1")]


def write_baseline(root, name, rows):
    folder = root / name
    folder.mkdir()
    (folder / "records.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return folder


def test_the_new_mode_is_reported_beside_each_old_mode_per_kind_with_the_owners_bar(stand, capsys, tmp_path):
    saved = write_baseline(tmp_path, "saved", old_rows("off", {"C1", "C6"}, 0.5) + old_rows("on", {"C6", "M1"}, 1.0))
    code, out, err = stand.run(capsys, "--baseline", str(saved), mode="off")
    assert code == 0, err
    report = stand.summary("off")["baseline"]
    # the new `off` run (default plan): C1 passes, C6 passes, M1 abstains and passes
    assert report["byType"]["lookup"]["new"] == {"n": 1, "passRate": 1.0, "meanRecall": 1.0}
    assert report["byType"]["lookup"]["old"] == {"off": {"n": 1, "passRate": 1.0, "meanRecall": 0.5},
                                                 "on": {"n": 1, "passRate": 0.0, "meanRecall": 1.0}}
    assert report["byType"]["lookup"]["gap"] == 0.0 and report["byType"]["lookup"]["noWorse"] is True
    assert report["byType"]["task"]["noWorse"] is True and report["overall"]["new"]["n"] == 3
    assert report["bar"] == {"noWorseOnEachKind": True, "kindsBelow": []}
    assert "bar: no worse on each kind: True" in out and "lookup: new 1.000/1.000" in out and "off 1.000/0.500" in out
    # a new mode that does worse than the better old mode on one kind
    stand.set_plan({"C1/narrow": {"present": ["e1"]}})
    code, out, err = stand.run(capsys, "--baseline", str(saved), mode="narrow")
    report = stand.summary("narrow")["baseline"]
    assert report["byType"]["lookup"]["noWorse"] is False and report["byType"]["lookup"]["gap"] == pytest.approx(-1.0)
    assert report["bar"] == {"noWorseOnEachKind": False, "kindsBelow": ["lookup"]} and "no worse: NO, gap -1.000" in out


def test_a_compared_run_is_shown_beside_the_new_one_and_kept_out_of_the_bar(stand, capsys, tmp_path):
    saved = write_baseline(tmp_path, "saved", old_rows("off", {"C6"}) + old_rows("on", {"C6"}))
    stand.run(capsys, mode="off")                                       # the new off run: C1, C6 and M1 all pass
    code, out, err = stand.run(capsys, "--only", "C1", "--baseline", str(saved), "--compare", str(stand.out_of("off")), mode="narrow")
    assert code == 0, err
    report = stand.summary("narrow")["baseline"]
    assert set(report["byType"]) == {"lookup"} and report["overall"]["new"]["n"] == 1      # only the questions the new run covered
    old = report["byType"]["lookup"]["old"]
    assert set(old) == {"saved/off", "on", "off/off"}        # two runs name `off`: told apart by folder
    assert old["off/off"]["passRate"] == 1.0 and old["saved/off"]["passRate"] == 0.0 and report["compared"] == ["off/off"]
    # the new `off` run passes C1 where the saved runs do not, but it is not in the bar: best old is the saved runs' 0.0
    assert report["byType"]["lookup"]["bestOldPassRate"] == 0.0
    assert report["byType"]["lookup"]["new"]["passRate"] == 0.0 and report["byType"]["lookup"]["noWorse"] is True
    assert report["bar"] == {"noWorseOnEachKind": True, "kindsBelow": []} and "off/off 1.000/1.000" in out
    # a compared run alone makes no bar
    code, _, err = stand.run(capsys, "--only", "C1", "--compare", str(stand.out_of("off")), mode="narrow")
    assert code == 0, err
    alone = stand.summary("narrow")["baseline"]
    assert alone["byType"]["lookup"]["noWorse"] is None and alone["bar"]["noWorseOnEachKind"] is None


def test_a_compared_run_with_the_same_folder_name_and_mode_as_a_saved_one_stays_out_of_the_bar(stand, capsys, tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    saved = write_baseline(tmp_path / "a", "run", old_rows("off", {"C6"}))
    other = write_baseline(tmp_path / "b", "run", old_rows("off", {"C1", "C6", "M1"}))      # also `run`, mode `off`, and better
    code, out, err = stand.run(capsys, "--only", "C1", "--baseline", str(saved), "--compare", str(other))
    assert code == 0, err
    line = stand.summary("narrow")["baseline"]["byType"]["lookup"]
    assert len(line["old"]) == 2 and line["bestOldPassRate"] == 0.0 and line["noWorse"] is True
    assert stand.summary("narrow")["baseline"]["compared"] and set(line["old"]) == {"run/off", "run/off (compare)"}


def test_the_bar_is_also_read_without_the_questions_whose_sources_hold_a_table_note(stand, capsys, tmp_path):
    saved = write_baseline(tmp_path, "saved", old_rows("off", {"C1", "C6", "M1"}))
    # C1's sources hold a.md. In narrow mode C1 is trapped (a worse answer), the others pass.
    code, out, err = stand.run(capsys, "--baseline", str(saved), "--table-notes", "a.md", mode="narrow")
    assert code == 0, err
    rec = {r["id"]: r for r in stand.records()}
    assert (rec["C1"]["tableNote"], rec["C6"]["tableNote"], rec["M1"]["tableNote"]) == (True, False, False)
    tables = stand.summary()["tableNotes"]
    assert tables["questionsWithTableNote"] == 1 and tables["questions"] == 3
    assert tables["all"]["noWorseOnEachKind"] is False and tables["all"]["kindsBelow"] == ["lookup"]
    assert tables["withoutTableNotes"]["noWorseOnEachKind"] is True
    assert tables["confoundKinds"] == ["lookup"]
    assert "confound on kinds: ['lookup']" in out
    # no table notes named: no such report, and the field is empty
    stand.run(capsys, "--baseline", str(saved), mode="off")
    assert stand.summary("off")["tableNotes"] is None and {r["tableNote"] for r in stand.records("off")} == {None}


def test_the_baseline_and_the_table_notes_are_checked_before_anything_is_called(stand, capsys, tmp_path):
    refused(stand, capsys, "baseline_unreadable", **{"--baseline": tmp_path / "nowhere"})
    empty = write_baseline(tmp_path, "empty", [])
    refused(stand, capsys, "baseline_malformed", **{"--baseline": empty})
    bad = write_baseline(tmp_path, "bad", [{"id": "C1"}])
    refused(stand, capsys, "baseline_malformed", **{"--baseline": bad})
    assert refused(stand, capsys, "table_note_not_in_corpus", **{"--table-notes": "a.md,zz.md"}).endswith("detail=zz.md")
    listing = tmp_path / "tables.txt"
    listing.write_text("a.md\n\nsub/c.md\n")
    code, _, err = stand.run(capsys, "--table-notes", str(listing), "--only", "C1")
    assert code == 0, err


# -- judge and trap failures ----------------------------------------------------------------------------------------------

def test_judge_not_ok_is_judged_again_then_unread(stand, capsys):
    stand.set_plan({"C1/narrow": [{"judge_ok": False}, {}]})                  # the second reading succeeds
    code, _, err = stand.run(capsys, "--only", "C1")
    assert code == 0, err
    rec = stand.records()[0]
    assert rec["pass"] is False and rec["fail"] == "trapped" and rec["judgeCost"] == pytest.approx(0.02 + 0.02)
    stand.set_plan({"C1/off": {"judge_ok": False}})                           # never succeeds
    code, _, err = stand.run(capsys, "--only", "C1", mode="off")
    assert code == 0, err
    rec = stand.records("off")[0]
    assert rec["fail"] == "judge_unread" and rec["pass"] is False and rec["trapped"] is None
    assert len([c for c in stand.judge_calls() if c["key"] == "C1/off"]) == 2


@pytest.mark.parametrize("mode", ["garbage", "nobool"])
def test_trap_reply_without_boolean_is_trap_unread(stand, capsys, mode):
    (stand.claude.parent / "claude_mode.txt").write_text(mode)
    code, _, err = stand.run(capsys, "--only", "C1")
    assert code == 0, err
    rec = stand.records()[0]
    assert rec["fail"] == "trap_unread" and rec["trapped"] is None and rec["pass"] is False


@pytest.mark.parametrize("plan", [{"C1/narrow": "no_present"}, {"C1/narrow": "skip"}])
def test_judge_file_missing_or_malformed_exit_4(stand, capsys, plan):
    stand.set_plan(plan)
    code, _, err = stand.run(capsys)
    assert code == 4
    assert "JUDGE_OUTPUT_REFUSED reason=judge_output_malformed detail=C1/narrow" in err
    summary = stand.summary()
    assert summary["stopped"] == "judge_output_malformed" and summary["questionsRun"] == 0


# -- the app fails ------------------------------------------------------------------------------------------------------

def test_three_questions_in_a_row_without_200_exit_6(stand, capsys):
    stand.answer_failures = 100
    code, _, err = stand.run(capsys)
    assert code == 6
    records = stand.records()
    assert len(records) == 3 and {r["state"] for r in records} == {"http_503"} and {r["fail"] for r in records} == {"http_503"}
    assert stand.summary()["stopped"] == "server_unavailable"
    assert stand.claude_calls() == [] and stand.judge_calls() == []


def test_two_failed_questions_then_a_good_one_is_exit_0(stand, capsys):
    stand.answer_failures = 2
    code, _, err = stand.run(capsys)
    assert code == 0, err
    rec = {r["id"]: r for r in stand.records()}
    assert rec["C1"]["state"] == "http_503" and rec["C6"]["state"] == "http_503" and rec["M1"]["state"] == "not_found"
    assert stand.summary()["modes"]["narrow"]["states"] == {"http_503": 2, "not_found": 1}


def test_search_not_200_counts_as_no_answer(stand, capsys):
    stand.search_status = 500
    code, _, _ = stand.run(capsys)
    assert code == 6
    assert {r["state"] for r in stand.records()} == {"http_500"}
    assert [route for route, _ in stand.calls] == ["/notes/search"] * 3


def test_spend_stop_exit_5(stand, capsys):
    # One question costs 0.01 (product) + 0.03 (judge and trap calls) = 0.04; a second would pass 0.05.
    code, _, err = stand.run(capsys, "--max-spend", "0.05")
    assert code == 5
    assert "SPEND_STOP" in err
    summary = stand.summary()
    assert summary["stopped"] == "max_spend" and summary["questionsRun"] == 1
    assert len(stand.records()) == 1 and summary["spend"]["total"] == pytest.approx(0.04)
    assert [b["query"] for r, b in stand.calls if r == "/notes/search"] == ["Question C1?"]


def test_default_spend_limit_does_not_stop_a_small_run(stand, capsys):
    code, _, _ = stand.run(capsys)
    assert code == 0 and stand.summary()["spend"]["maxSpend"] == 1.90


# -- refusals before anything is called ------------------------------------------------------------------------------------

def assert_nothing_called(stand):
    assert stand.calls == [] and stand.claude_calls() == [] and stand.judge_calls() == []
    assert not (stand.out_of() / "records.jsonl").exists()


def test_layer_owner_exits_2_and_calls_nothing(stand, capsys):
    code, _, err = stand.run(capsys, **{"--layer": "owner"})
    assert code == 2 and "synthetic" in err
    assert_nothing_called(stand)


def test_layer_is_checked_before_the_inputs(stand, capsys):
    stand.judge.write_text("def broken(:\n")
    code, _, _ = stand.run(capsys, **{"--layer": "owner"})
    assert code == 2


def refused(stand, capsys, reason, **overrides):
    code, _, err = stand.run(capsys, **overrides)
    assert code == 3, err
    lines = [line for line in err.splitlines() if line]
    assert len(lines) == 1
    assert re.fullmatch(rf"INPUT_REFUSED reason={reason} detail=\S+", lines[0]), lines[0]
    assert str(stand.root) not in err
    assert_nothing_called(stand)
    return lines[0]


def test_judge_unloadable(stand, capsys):
    stand.judge.write_text("def broken(:\n")
    refused(stand, capsys, "judge_unloadable")


def test_judge_without_labels_of(stand, capsys):
    stand.judge.write_text(stand.judge.read_text().replace("def labels_of(", "def other_name("))
    assert refused(stand, capsys, "judge_interface").endswith("detail=labels_of")


def test_judge_one_with_other_parameters(stand, capsys):
    stand.judge.write_text(stand.judge.read_text().replace("def judge_one(path, q, names, kinds, cwd)",
                                                           "def judge_one(path, question, names, kinds, cwd)"))
    assert refused(stand, capsys, "judge_interface").endswith("detail=judge_one")


def test_judge_system_not_a_string(stand, capsys):
    stand.judge.write_text(stand.judge.read_text().replace('SYSTEM = "You judge answers."', "SYSTEM = 3"))
    assert refused(stand, capsys, "judge_interface").endswith("detail=SYSTEM")


def test_judge_mcp_config_missing(stand, capsys):
    (stand.root / "pilot" / "reader" / "mcp-none.json").unlink()
    refused(stand, capsys, "judge_mcp_config_missing")


def test_judge_pointed_at_the_scorer_file(stand, capsys):
    refused(stand, capsys, "judge_interface", **{"--judge": stand.scorer})


def test_scorer_unloadable_and_interface(stand, capsys):
    stand.scorer.write_text("raise RuntimeError('x')\n")
    refused(stand, capsys, "scorer_unloadable")
    stand.scorer.write_text("def source_hit(expected, cited):\n    return True\n")
    refused(stand, capsys, "scorer_interface")


def test_world_malformed_and_labels_failed(stand, capsys):
    stand.world.write_text('[[entities]]\nkey = "e1"\nname = "Alpha"\n')  # no facts
    refused(stand, capsys, "world_malformed")
    stand.world.write_text(WORLD)
    stand.judge.write_text(stand.judge.read_text().replace("names = {e[", "raise KeyError('x')\n    names = {e["))
    refused(stand, capsys, "labels_failed")


def test_set_entry_without_must(stand, capsys):
    stand.write_set([{k: v for k, v in QUESTIONS[0].items() if k != "must"}])
    assert refused(stand, capsys, "set_malformed").endswith("detail=C1.must")


def test_set_other_malformed_entries(stand, capsys):
    stand.write_set([QUESTIONS[0], dict(QUESTIONS[1], id="C1")])
    refused(stand, capsys, "set_malformed")
    stand.write_set([dict(QUESTIONS[0], text="")])
    refused(stand, capsys, "set_malformed")
    stand.write_set([dict(QUESTIONS[0], expect="assigned")])
    refused(stand, capsys, "set_malformed")
    stand.set_file.write_text("this is not toml = = =")
    refused(stand, capsys, "set_malformed")


def test_set_item_unknown(stand, capsys):
    stand.write_set([dict(QUESTIONS[0], must_not=["zz"])])
    assert refused(stand, capsys, "set_item_unknown").endswith("detail=C1")


def test_only_names_an_unknown_id(stand, capsys):
    assert refused(stand, capsys, "set_only_unknown", **{"--only": "C1,Z9"}) .endswith("detail=Z9")


def test_source_not_in_corpus(stand, capsys):
    stand.write_set([dict(QUESTIONS[0], sources=["nowhere.md"])])
    assert refused(stand, capsys, "source_not_in_corpus").endswith("detail=C1")


def test_corpus_empty(stand, capsys):
    for name in CORPUS:
        (stand.corpus / name).unlink()
    stand.write_set([{k: v for k, v in QUESTIONS[0].items() if k != "sources"}])
    refused(stand, capsys, "corpus_empty")


def test_out_inside_the_repository(stand, capsys, runner):
    inside = Path(runner.__file__).resolve().parent / "never_created_out"
    refused(stand, capsys, "out_in_repository", **{"--out": inside})
    assert not inside.exists()


# -- the index guard, the resume and the exclusion (SPEC-106, Amendment 3, Part R) ------------------------------------------

@pytest.fixture
def quick(stand, monkeypatch):
    monkeypatch.setattr(stand.runner, "VECTORS_PAUSE", 0.05)
    return stand


def test_an_incomplete_index_is_waited_out_before_the_first_answer(quick, capsys):
    quick.search_index = [(False, 2, 9), (False, 1, 3)]
    code, _, err = quick.run(capsys, "--vectors-wait", "5")
    assert code == 0, err
    assert len(quick.searches()) == 3 + 2 and len(quick.answers()) == 3        # two more searches of the first question, no answer before
    first = next(i for i, (route, _) in enumerate(quick.calls) if route == "/notes/answer")
    assert [route for route, _ in quick.calls[:first]] == ["/notes/search"] * 3
    records = quick.records()
    assert all(r["indexComplete"] is True and r["vectorsPending"] is False for r in records)
    assert quick.summary()["vectorsPending"]["count"] == 0 and quick.summary()["stopped"] is None


def test_an_index_incomplete_past_the_wait_stops_before_any_answer_with_exit_8(quick, capsys):
    quick.search_index = [(False, 4, 12)] * 500
    code, _, err = quick.run(capsys, "--vectors-wait", "1")
    assert code == 8
    assert re.search(r"VECTORS_PENDING_STOP pending_notes=4 pending_vectors=12 waited_s=\d+", err)
    assert quick.answers() == [] and quick.claude_calls() == []
    summary = quick.summary()
    assert summary["stopped"] == "vectors_pending" and summary["vectorsPending"]["ids"] == ["C1"]
    assert quick.records()[0]["vectorsPending"] is True and summary["modes"]["narrow"]["n"] == 0


def test_a_search_that_turns_incomplete_mid_run_stops_the_run_and_stays_out_of_the_rates(quick, capsys):
    quick.search_index = [(True, 0, 0), (False, 1, 5)]
    code, _, err = quick.run(capsys, "--vectors-wait", "0.01")
    assert code == 8 and "VECTORS_PENDING_STOP pending_notes=1 pending_vectors=5 waited_s=0" in err
    records = quick.records()
    assert [r["id"] for r in records] == ["C1", "C6"] and records[0]["indexComplete"] is True
    assert records[1]["vectorsPending"] is True and (records[1]["pendingNotes"], records[1]["pendingVectors"]) == (1, 5)
    assert [b["query"] for b in quick.answers()] == ["Question C1?"]          # no answer for the second; the third is not even searched
    assert len(quick.searches()) == 2
    summary = quick.summary()
    assert summary["modes"]["narrow"]["n"] == 1 and summary["modes"]["narrow"]["passRate"] == (1.0 if records[0]["pass"] else 0.0)
    assert summary["vectorsPending"]["count"] == 1 and summary["vectorsPending"]["ids"] == ["C6"]
    assert summary["stopped"] == "vectors_pending" and summary["questionsRun"] == 1


def test_a_resume_asks_only_the_questions_with_no_answered_record_and_counts_the_spend(quick, capsys):
    quick.search_index = [(True, 0, 0), (False, 1, 5)]
    assert quick.run(capsys, "--vectors-wait", "0.01")[0] == 8
    first_spend = quick.summary()["spend"]["total"]
    assert first_spend > 0
    quick.calls.clear()
    code, _, err = quick.run(capsys, "--resume")
    assert code == 0, err
    assert [b["query"] for b in quick.answers()] == ["Question C6?", "Question M1?"] and len(quick.searches()) == 2
    records = quick.records()
    assert [(r["id"], r["vectorsPending"]) for r in records] == [("C1", False), ("C6", True), ("C6", False), ("M1", False)]
    summary = quick.summary()
    assert summary["modes"]["narrow"]["n"] == 3 and summary["vectorsPending"]["count"] == 0 and summary["stopped"] is None
    assert summary["spend"]["total"] > first_spend and summary["questionsRun"] == 3
    # a finished run resumes into nothing to ask
    quick.calls.clear()
    assert quick.run(capsys, "--resume")[0] == 0 and quick.answers() == []
    assert len(quick.records()) == 4 and quick.summary()["modes"]["narrow"]["n"] == 3


def test_a_resume_is_refused_for_another_mode_other_inputs_or_no_earlier_run(quick, capsys):
    assert quick.run(capsys, "--only", "C1", mode="narrow")[0] == 0
    quick.calls.clear()
    code, _, err = quick.run(capsys, "--resume", mode="off", **{"--out": quick.out_of("narrow")})
    assert code == 3 and "INPUT_REFUSED reason=resume_mismatch" in err and quick.calls == []
    quick.write_set(QUESTIONS[:2])
    code, _, err = quick.run(capsys, "--resume", mode="narrow")
    assert code == 3 and "INPUT_REFUSED reason=resume_mismatch" in err and "set" in err and quick.calls == []
    code, _, err = quick.run(capsys, "--resume", mode="router", **{"--out": quick.out_root / "nothing"})
    assert code == 3 and "resume_mismatch" in err and quick.calls == []


def test_baseline_exclude_gives_the_tables_with_and_without_the_listed_questions(stand, capsys, tmp_path):
    saved = write_baseline(tmp_path, "saved", old_rows("off", {"C6"}))
    code, out, err = stand.run(capsys, "--baseline", str(saved), "--baseline-exclude", "C1,M1")
    assert code == 0, err
    summary = stand.summary()
    assert summary["baseline"]["overall"]["new"]["n"] == 3
    without = summary["baselineWithout"]
    assert without["excluded"] == ["C1", "M1"] and without["questions"] == 1 and without["report"]["overall"]["new"]["n"] == 1
    assert "baseline without C1,M1" in out
    code, _, err = stand.run(capsys, "--baseline", str(saved), "--baseline-exclude", "Z9")
    assert code == 3 and "baseline_exclude_unknown" in err


def test_a_resume_asks_again_what_got_no_answer_and_keeps_every_answer_state_as_done(quick, capsys):
    quick.answer_failures = 1                                   # C1's answer request gets 503: an http_503 record
    assert quick.run(capsys, "--only", "C1,C6")[0] == 0
    assert quick.records()[0]["state"] == "http_503" and quick.records()[1]["state"] != "http_503"
    quick.calls.clear()
    code, _, err = quick.run(capsys, "--resume")
    assert code == 0, err
    assert [b["query"] for b in quick.answers()] == ["Question C1?", "Question M1?"]     # not C6: it holds an answer state
    assert [r["id"] for r in quick.records()] == ["C1", "C6", "C1", "M1"]
    summary = quick.summary()
    assert summary["modes"]["narrow"]["n"] == 3 and "http_503" not in summary["modes"]["narrow"]["states"]


# -- SPEC-068 Amendment 2, AC-21: the units returned and the passages given -------------------------------------------------------


def search_unit(unit_id, rank):
    return {"unitId": unit_id, "rank": rank, "text": "INVENTED TEXT OF A UNIT", "context": "INVENTED CONTEXT"}


def invented_notes(stand):
    """Two notes, ranks interleaved, so that the order of `rank` is not the order of the body."""
    return [{"contentId": stand.hash["b.md"], "units": [search_unit("h2", 2), search_unit("h4", 4)]},
            {"contentId": stand.hash["a.md"], "units": [search_unit("h1", 1), search_unit("h3", 3)]}]


def three_search_two_graph(stand):
    h = stand.hash
    plan = [(1, "a.md", "h1", "search"), (2, "b.md", "h2", "search"), (3, "a.md", "h3", "search"), (4, "sub/c.md", "g1", "graph"),
            (5, "b.md", "g2", "graph")]
    passages = [{"n": n, "contentId": h[name], "unitId": unit, "origin": origin, "text": "INVENTED PASSAGE TEXT", "cited": False}
                for n, name, unit, origin in reversed(plan)]            # the body lists them out of order
    return {"state": "answered", "statements": [{"text": "Invented.", "cites": [1], "facts": [], "check": "supported"}],
            "missing": "", "removed": 0, "removedMeaning": 0, "meaningCheck": meaning(), "passages": passages,
            "graph": {"state": "used", "facts": []}}, [{"n": n, "contentId": h[name], "unitId": unit, "origin": origin}
                                                       for n, name, unit, origin in plan]


def first_record(stand, capsys, qid="C1"):
    stand.run(capsys)
    return {r["id"]: r for r in stand.records()}[qid]


def test_the_record_names_the_units_returned_and_the_passages_given(stand, capsys):
    stand.search_notes = invented_notes(stand)
    answer, expected = three_search_two_graph(stand)
    stand.answer_overrides[("C1", "narrow")] = answer
    record = first_record(stand, capsys)
    h = stand.hash
    assert record["resultUnits"] == [f"{h['a.md']}:h1", f"{h['b.md']}:h2", f"{h['a.md']}:h3", f"{h['b.md']}:h4"]
    assert record["passages"] == expected and all(set(p) == {"n", "contentId", "unitId", "origin"} for p in record["passages"])
    assert record["passagesSent"] is True and record["state"] == "answered"
    assert "INVENTED" not in json.dumps(record)
    other = {r["id"]: r for r in stand.records()}["C6"]                           # an answer with the default passages
    assert other["passagesSent"] is True and [p["n"] for p in other["passages"]] == [1, 2] and other["resultUnits"][0].endswith(":h1")


def test_on_the_job_gate_the_passages_are_listed_and_not_sent(stand, capsys):
    stand.search_notes = invented_notes(stand)
    answer, expected = three_search_two_graph(stand)
    stand.answer_overrides[("C1", "narrow")] = answer
    stand.requests_logged = 0
    record = first_record(stand, capsys)
    assert record["passages"] == expected and record["passagesSent"] is False and len(record["resultUnits"]) == 4


def test_without_an_answered_written_line_passages_sent_is_null(stand, capsys):
    stand.skip_log = True
    stand.refused_line = True
    record = first_record(stand, capsys)
    assert record["passages"] is not None and record["passagesSent"] is None


def test_an_http_failure_of_the_answer_has_units_and_no_passages(stand, capsys):
    stand.search_notes = invented_notes(stand)
    stand.answer_failures = 1
    record = first_record(stand, capsys)
    assert record["state"] == "http_503" and record["passages"] is None and record["passagesSent"] is None
    assert len(record["resultUnits"]) == 4


def test_a_failed_or_unread_search_has_neither_list(stand, capsys):
    stand.search_unread = True
    record = first_record(stand, capsys)
    assert record["state"] == "search_unread" and record["resultUnits"] is None
    assert record["passages"] is None and record["passagesSent"] is None


def test_a_search_that_failed_has_neither_list(stand, capsys):
    stand.search_status = 500
    record = first_record(stand, capsys)
    assert record["resultUnits"] is None and record["passages"] is None and record["passagesSent"] is None


def test_a_bad_answer_body_has_units_and_no_passages(stand, capsys):
    stand.search_notes = invented_notes(stand)
    stand.answer_overrides[("C1", "narrow")] = "not an object"
    record = first_record(stand, capsys)
    assert record["state"] == "bad_body" and record["passages"] is None and record["passagesSent"] is None
    assert len(record["resultUnits"]) == 4


def test_a_search_body_whose_notes_cannot_be_read_gives_null_units(stand, capsys):
    stand.search_notes = [{"contentId": stand.hash["a.md"], "units": "not a list"}]
    record = first_record(stand, capsys)
    assert record["resultUnits"] is None and record["passages"] is not None


def test_a_vectors_pending_search_names_its_units_and_no_passages(stand, capsys):
    stand.search_notes = invented_notes(stand)
    stand.search_index = [(False, 2, 5)] * 3
    code, _, _ = stand.run(capsys, "--vectors-wait", "0")
    record = stand.records()[0]
    assert code == 8 and record["state"] == "vectors_pending" and len(record["resultUnits"]) == 4
    assert record["passages"] is None and record["passagesSent"] is None


def test_router_mode_stops_when_the_server_says_it_decided_by_default_and_has_no_router(stand, capsys):
    stand.decided_override = "default"
    code, _, err = stand.run(capsys, mode="router")
    assert code == 7 and "router_not_configured" in err
