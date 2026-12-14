"""The measurement runner (`scenarios/graph_compare.py`, SPEC-105 "The measurement"), loaded by path.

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
        self.answer_overrides = {}      # (qid, graph) -> answer dict or ("state", ...)
        self.log_cost = {}              # (qid, graph) -> text of cost= in the log; default "0.0100"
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
        self.out = root / "out"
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
                        return self.reply(200, {"notes": []}, [("x-operation-id", f"S-{number}")])
                    failing = stand.answer_failures > 0
                    stand.answer_failures -= 1 if failing else 0
                if failing:
                    return self.reply(503, {"error": "down"})
                qid = re.search(r"Question (\w+)\?", body["query"]).group(1)
                graph = body["graph"]
                answer = stand.answer_overrides.get((qid, graph)) or stand.default_answer(qid, graph)
                operation_id = f"A-{number}"
                cost = stand.log_cost.get((qid, graph), "0.0100")
                with open(stand.log_path, "a") as handle:
                    handle.write("not json at all ANSWER_WRITTEN\n")
                    handle.write('dev-run | {"block": "ANSWER_WRITTEN", "operation_id": "' + operation_id + '", "cost": "bad"\n')
                    handle.write(json.dumps({"source": "python", "operation_id": f"A-0{number}", "cost": "0.5",
                                             "block": "ANSWER_WRITTEN"}) + "\n")
                    handle.write(json.dumps({"source": "python", "operation_id": operation_id, "cost": "9",
                                             "block": "ANSWER_REFUSED"}) + "\n")
                    if qid == "C1":         # the child logs the check before the answer's line; a decoy line has another ID
                        handle.write(json.dumps({"source": "python", "operation_id": f"A-0{number}", "checkable_by_code": "9",
                                                 "block": "ANSWER_CHECKED"}) + "\n")
                        handle.write("2|app-server | " + json.dumps({"source": "python", "operation_id": operation_id,
                                                                     "checkable_by_code": "2" if graph else "1",
                                                                     "block": "ANSWER_CHECKED"}) + "\n")
                    handle.write("2|app-server | " + json.dumps({"source": "python", "operation_id": operation_id, "graph": "x",
                                                                 "cost": str(cost), "requests": 1, "block": "ANSWER_WRITTEN"}) + "\n")
                return self.reply(200, {"operationId": operation_id, "searchOperationId": body["searchOperationId"],
                                        "searchReused": True, "answer": answer})

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    # -- running the runner ---------------------------------------------------------------------------------------------

    def argv(self, **overrides):
        values = {"--server": self.url, "--set": self.set_file, "--world": self.world, "--judge": self.judge,
                  "--scorer": self.scorer, "--corpus": self.corpus, "--server-log": self.log_path,
                  "--judge-cwd": self.judge_cwd, "--claude": self.claude, "--out": self.out, "--layer": "synthetic"}
        values.update(overrides)
        out = []
        for key, value in values.items():
            if value is not None:
                out += [key, str(value)]
        return out

    def run(self, capsys, *extra, **overrides):
        code = self.runner.main(self.argv(**overrides) + list(extra))
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    def records(self):
        return [json.loads(line) for line in (self.out / "records.jsonl").read_text().splitlines()]

    def summary(self):
        return json.loads((self.out / "summary.json").read_text())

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

    def answer_order(self):
        return [(re.search(r"Question (\w+)\?", b["query"]).group(1), b["graph"]) for r, b in self.calls if r == "/notes/answer"]


@pytest.fixture
def stand(tmp_path, runner):
    s = Stand(tmp_path, runner)
    yield s
    s.server.shutdown()
    s.server.server_close()


def by_key(records):
    return {(r["id"], r["mode"]): r for r in records}


# -- the full run ---------------------------------------------------------------------------------------------------------

def test_full_run_records_summary_and_files(stand, capsys):
    stand.set_plan({"C6/off": {"present": [], "abstained": True}, "C6/on": {"present": ["e3"], "abstained": True},
                    "M1/on": {"abstained": False}})
    code, out, err = stand.run(capsys)
    assert code == 0, err
    records = stand.records()
    assert len(records) == 6
    assert {r["mode"] for r in records} == {"off", "on"}
    rec = by_key(records)

    # Every field the specification lists for a record is there.
    required = {"id", "category", "type", "mode", "searchOperationId", "operationId", "searchReused", "state", "reason",
                "statements", "removed", "removedMeaning", "meaningCheck", "notNeeded", "checkableByCode", "graphState", "factsSent", "factsCited",
                "graphPassagesSent", "graphPassagesCited", "citedContentIds", "citedPaths", "seconds", "cost", "costSource",
                "present", "extras", "abstained", "judgeCost", "trapped", "recall", "precision", "noise", "sourceHit", "pass",
                "fail"}
    for r in records:
        assert required <= set(r)
        assert r["searchReused"] is True and r["searchOperationId"].startswith("S-")

    # The search is made once per question and both answers carry its operation ID and the request fields.
    searches = [b for route, b in stand.calls if route == "/notes/search"]
    assert [b["query"] for b in searches] == ["Question C1?", "Question C6?", "Question M1?"]
    assert all(b == {"query": b["query"], "limit": 8, "unitsPerNote": 3} for b in searches)
    answers = [b for route, b in stand.calls if route == "/notes/answer"]
    assert len(answers) == 6
    for b in answers:
        assert set(b) == {"query", "limit", "unitsPerNote", "searchOperationId", "graph"}
        assert b["limit"] == 8 and b["unitsPerNote"] == 3 and isinstance(b["graph"], bool)
    assert rec["C1", "off"]["searchOperationId"] == rec["C1", "on"]["searchOperationId"]

    # The order of the two modes alternates by question: the 1st, 3rd, ... question runs graph off first.
    assert stand.answer_order() == [("C1", False), ("C1", True), ("C6", True), ("C6", False), ("M1", False), ("M1", True)]

    # Reader files: one compact line in the judge's form, with the paths of the cited passages in cite order.
    on_file = stand.out / "on" / "C1.jsonl"
    lines = on_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and lines[0].startswith("{") and '"type":"result"' in lines[0]
    outer = json.loads(lines[0])
    assert lines[0] == json.dumps(outer, separators=(",", ":"), ensure_ascii=False)
    assert set(outer) == {"type", "result", "total_cost_usd", "duration_ms"}
    assert outer["total_cost_usd"] == 0.01 and isinstance(outer["duration_ms"], int)
    blocks = re.findall(r"```json\s*(\{.*?\})\s*```", outer["result"], re.S)
    body = json.loads(blocks[-1])
    assert body == {"answer": "Alpha did WRONG things — Привет. [2] [1] Second. [2]",
                    "context": [], "sources": ["b.md", "a.md"]}
    off_body = json.loads(re.findall(r"```json\s*(\{.*?\})\s*```", json.loads((stand.out / "off" / "C1.jsonl").read_text())["result"], re.S)[-1])
    assert off_body == {"answer": "Alpha did it. [1] [2]", "context": [], "sources": ["a.md", "b.md"]}
    # not_found: the missing text when there is one, else the fixed line.
    c6 = json.loads(re.findall(r"```json\s*(\{.*?\})\s*```", json.loads((stand.out / "on" / "C6.jsonl").read_text())["result"], re.S)[-1])
    assert c6["answer"] == "Not assigned yet."
    m1 = json.loads(re.findall(r"```json\s*(\{.*?\})\s*```", json.loads((stand.out / "off" / "M1.jsonl").read_text())["result"], re.S)[-1])
    assert m1["answer"] == "The notes found do not answer this question." and m1["sources"] == []
    # The judge read each file through its own rule, was called with the set's entry and the given working folder.
    calls = stand.judge_calls()
    assert len(calls) == 6 and all(c["cwd"] == str(stand.judge_cwd) for c in calls)
    first = next(c for c in calls if c["key"] == "C1/on")
    assert first["q"]["id"] == "C1" and first["q"]["must"] == ["e1", "f1"] and first["context"] == []
    for mode in ("off", "on"):
        for qid in ("C1", "C6", "M1"):
            assert (stand.out / mode / f"{qid}.judge.json").is_file()

    # Records: ids from the answer, cited IDs and paths in cite order, counters.
    c1_on, c1_off = rec["C1", "on"], rec["C1", "off"]
    assert c1_on["citedPaths"] == ["b.md", "a.md"]
    assert c1_on["citedContentIds"] == [stand.hash["b.md"], stand.hash["a.md"]]
    assert c1_on["factsSent"] == 2 and c1_on["factsCited"] == 1 and c1_on["statementsWithFacts"] == 1
    assert c1_on["graphPassagesSent"] == 2 and c1_on["graphPassagesCited"] == 1 and c1_on["graphState"] == "used"
    assert c1_off["factsSent"] == 0 and c1_off["graphState"] == "off" and c1_off["graphPassagesSent"] == 0
    assert c1_on["statements"] == 2 and c1_on["removed"] == 3 and c1_on["removedMeaning"] == 1
    assert c1_on["meaningCheck"]["version"] == "c1" and c1_on["operationId"].startswith("A-")
    assert c1_on["cost"] == 0.01 and c1_on["costSource"] == "log"
    assert (c1_on["notNeeded"], c1_off["notNeeded"], rec["C6", "on"]["notNeeded"]) == (1, 0, 0)
    assert (c1_on["checkableByCode"], c1_off["checkableByCode"]) == (2, 1)
    assert rec["C6", "on"]["checkableByCode"] is None and rec["M1", "off"]["checkableByCode"] is None
    assert c1_on["seconds"] >= 0

    # The trap call: once per mode for C1 and C6 (they carry a trap), none for M1; the judge's command line, in the given cwd.
    traps = stand.claude_calls()
    assert len(traps) == 4
    argv = traps[0]
    assert argv[0] == "-p" and argv[2:4] == ["--model", "judge-model"] and argv[4:6] == ["--system-prompt", "You judge answers."]
    assert argv[6:8] == ["--tools", ""] and argv[8] == "--mcp-config" and argv[9].endswith("reader/mcp-none.json")
    assert argv[10:] == ["--strict-mcp-config", "--setting-sources", "local", "--settings", '{"disableAllHooks": true}',
                         "--no-session-persistence", "--output-format", "json"]
    assert "reads proposed as approved" in "".join(t[1] for t in traps) and "Question C1?" in "".join(t[1] for t in traps)
    assert c1_off["trapped"] is False and c1_on["trapped"] is True and rec["M1", "on"]["trapped"] is None

    # Scoring: C1 on is trapped; C6 passes by abstention (off) and fails on noise (on); unknown passes only when it abstains.
    assert c1_off["pass"] is True and c1_off["fail"] is None
    assert c1_on["pass"] is False and c1_on["fail"] == "trapped"
    assert c1_off["recall"] == 1.0 and c1_off["precision"] == 1.0 and c1_off["noise"] == 0
    assert c1_off["sourceHit"] is True and rec["C6", "off"]["sourceHit"] is None
    assert rec["M1", "off"]["pass"] is True and rec["M1", "off"]["recall"] is None and rec["M1", "off"]["precision"] is None
    assert c1_on["judgeCost"] == pytest.approx(0.03) and c1_on["costSource"] == "log"

    summary = stand.summary()
    assert summary["stopped"] is None and summary["questionsRun"] == 3
    assert summary["spend"]["product"] == pytest.approx(0.06)
    assert summary["spend"]["judge"] == pytest.approx(0.14)
    assert summary["spend"]["total"] == pytest.approx(0.20)
    off, on = summary["modes"]["off"], summary["modes"]["on"]
    assert off["n"] == 3 and off["passRate"] == 1.0 and on["passRate"] == 0.0
    assert off["meanRecall"] == pytest.approx(0.5) and on["meanRecall"] == pytest.approx(0.5)
    assert off["meanPrecision"] == 1.0 and on["meanPrecision"] == pytest.approx(0.5)
    assert off["noiseTotal"] == 0 and on["noiseTotal"] == 1
    assert off["trapHits"] == 0 and on["trapHits"] == 1
    assert off["trapsUntagged"] == {"ids": [], "count": 0} and on["trapsUntagged"] == {"ids": ["C1"], "count": 1}
    assert off["checkableByCode"] == 1 and on["checkableByCode"] == 2
    assert off["rightDontKnow"] == {"right": 1, "of": 1}
    assert off["falseDontKnow"] == 0 and on["falseDontKnow"] == 0
    assert off["sourceHitRate"] == 1.0 and on["sourceHitRate"] == 1.0
    assert off["states"] == {"answered": 1, "not_found": 2} and on["states"] == off["states"]
    assert on["removedByCitationCheck"] == 2 and on["removedByMeaningCheck"] == 1
    assert on["factsSent"] == 2 and on["factsCited"] == 1 and on["statementsWithFacts"] == 1
    assert "factsSent" not in off
    assert off["judgeCost"] == pytest.approx(0.07) and off["costPerAnswer"] == pytest.approx(0.01)
    assert off["secondsMedian"] is not None and off["secondsMax"] >= off["secondsMedian"]
    assert set(summary["byCategory"]["off"]) == {"people", "tasks", "other"}
    assert set(summary["byType"]["on"]) == {"lookup", "task", "unknown"}
    assert summary["byCategory"]["off"]["people"] == {"n": 1, "passRate": 1.0, "meanRecall": 1.0}
    assert summary["subsets"]["needs_graph"]["on"]["n"] == 1 and summary["subsets"]["needs_graph"]["on"]["passRate"] == 0.0
    assert summary["subsets"]["tests_check"]["off"]["n"] == 1 and summary["subsets"]["tests_check"]["off"]["passRate"] == 1.0
    assert summary["pairwise"]["worse"] == ["C1", "C6", "M1"] and summary["pairwise"]["better"] == []
    assert summary["pairwise"]["counts"] == {"better": 0, "worse": 3, "same": 0}
    assert "passRate" in out and "pairwise" in out and "trapsUntagged[on]: 1 ['C1']" in out and "trapsUntagged[off]: 0 []" in out


def test_c6_not_assigned_rule(stand, capsys):
    # Abstained, a must item missing: passes. Not abstained and the must item missing: fails on recall. Abstained but a
    # must_not item present: fails on noise. The trap is checked in every case.
    stand.set_plan({"C6/off": {"present": [], "abstained": True},
                    "C6/on": {"present": [], "abstained": False},
                    "C1/off": {"present": ["e1", "f1"]}, "C1/on": {"present": ["e1", "f1"]}})
    stand.run(capsys, "--only", "C6")
    rec = by_key(stand.records())
    assert rec["C6", "off"]["pass"] is True and rec["C6", "off"]["fail"] is None and rec["C6", "off"]["recall"] == 0.0
    assert rec["C6", "on"]["pass"] is False and rec["C6", "on"]["fail"] == "recall"
    stand.set_plan({"C6/off": {"present": ["e2"], "abstained": False}, "C6/on": {"present": ["e3"], "abstained": True}})
    stand.run(capsys, "--only", "C6")
    rec = by_key(stand.records())
    assert rec["C6", "off"]["pass"] is True  # every must item present
    assert rec["C6", "on"]["fail"] == "noise"
    s = stand.summary()
    assert s["modes"]["off"]["falseDontKnow"] == 0 and s["modes"]["on"]["falseDontKnow"] == 0  # not counted for C6


def test_false_dont_know_and_unknown_fail(stand, capsys):
    stand.set_plan({"C1/off": {"present": [], "abstained": True}, "M1/on": {"abstained": False}})
    code, _, err = stand.run(capsys)
    assert code == 0, err
    rec = by_key(stand.records())
    assert rec["C1", "off"]["fail"] == "recall" and rec["M1", "on"]["fail"] == "not_abstained"
    s = stand.summary()
    assert s["modes"]["off"]["falseDontKnow"] == 1
    assert s["modes"]["on"]["rightDontKnow"] == {"right": 0, "of": 1}


def test_only_restarts_alternation_and_runs_just_those(stand, capsys):
    code, _, err = stand.run(capsys, "--only", "C6,M1")
    assert code == 0, err
    assert stand.answer_order() == [("C6", False), ("C6", True), ("M1", True), ("M1", False)]
    assert len(stand.records()) == 4 and stand.summary()["questionsTotal"] == 2


def test_states_not_judged_and_rejected_line(stand, capsys):
    stand.answer_overrides[("C6", False)] = {"state": "not_configured", "statements": [], "missing": None, "removed": 0,
                                             "passages": [], "graph": {"state": "off", "facts": []}}
    stand.answer_overrides[("C1", True)] = {"state": "rejected", "statements": [], "missing": None, "removed": 2,
                                            "passages": [], "graph": {"state": "used", "facts": []}}
    code, _, err = stand.run(capsys)
    assert code == 0, err
    rec = by_key(stand.records())
    assert rec["C6", "off"]["state"] == "not_configured" and rec["C6", "off"]["fail"] == "not_configured"
    assert rec["C6", "off"]["pass"] is False and rec["C6", "off"]["present"] is None
    assert not (stand.out / "off" / "C6.jsonl").exists()
    assert {c["key"] for c in stand.judge_calls()} == {"C1/off", "C1/on", "C6/on", "M1/off", "M1/on"}
    reader = json.loads((stand.out / "on" / "C1.jsonl").read_text())
    body = json.loads(re.findall(r"```json\s*(\{.*?\})\s*```", reader["result"], re.S)[-1])
    assert body["answer"] == "No answer was shown: every statement failed the check against its sources."
    assert stand.summary()["modes"]["off"]["states"]["not_configured"] == 1


def test_cost_without_log_line_or_log(stand, capsys):
    stand.log_cost[("M1", False)] = "-"
    stand.run(capsys)
    rec = by_key(stand.records())
    assert rec["M1", "off"]["cost"] == 0.0 and rec["M1", "off"]["costSource"] == "none"
    assert rec["M1", "on"]["costSource"] == "log"
    code, _, err = stand.run(capsys, **{"--server-log": None})
    assert code == 0, err
    assert {r["costSource"] for r in stand.records()} == {"none"} and stand.summary()["spend"]["product"] == 0.0
    assert {r["checkableByCode"] for r in stand.records()} == {None} and stand.summary()["modes"]["on"]["checkableByCode"] == 0


def test_the_server_log_is_read_from_a_lines_first_brace(runner, tmp_path):
    log = tmp_path / "server.log"
    log.write_text("\n".join([
        "invented-process | " + json.dumps({"block": "ANSWER_WRITTEN", "operation_id": "OP-9", "cost": "0.25"}),
        "[2026-12-14 10:00:00] app-server: " + json.dumps({"block": "ANSWER_CHECKED", "operation_id": "OP-9", "checkable_by_code": 3}),
        "pre{fix " + json.dumps({"block": "ANSWER_CHECKED", "operation_id": "OP-8", "checkable_by_code": 5}),    # from its first `{`: no object
        "ANSWER_WRITTEN operation_id=OP-9 cost=7 without any brace",
        "dev | {not an object ANSWER_WRITTEN OP-9",
        "dev | [1, 2, 3]",
        ""]), encoding="utf-8")
    assert runner.log_entry("no brace at all") is None and runner.log_entry("x | [1]") is None and runner.log_entry("x | {oops") is None
    assert runner.log_entry('process-1 | {"block": "A", "n": 1} ') == {"block": "A", "n": 1}
    assert runner.log_cost(log, "OP-9") == (0.25, "log")
    assert runner.log_checkable_by_code(log, "OP-9") == 3 and runner.log_checkable_by_code(log, "OP-8") is None


# -- judge and trap failures ----------------------------------------------------------------------------------------------

def test_judge_not_ok_is_judged_again_then_unread(stand, capsys):
    stand.set_plan({"C1/off": [{"judge_ok": False}, {}],                      # second reading succeeds
                    "C1/on": {"judge_ok": False}})                            # never succeeds
    code, _, err = stand.run(capsys, "--only", "C1")
    assert code == 0, err
    rec = by_key(stand.records())
    assert rec["C1", "off"]["pass"] is True and rec["C1", "off"]["judgeCost"] == pytest.approx(0.02 + 0.02)
    assert rec["C1", "on"]["fail"] == "judge_unread" and rec["C1", "on"]["pass"] is False
    assert rec["C1", "on"]["trapped"] is None
    assert len([c for c in stand.judge_calls() if c["key"] == "C1/on"]) == 2


@pytest.mark.parametrize("mode", ["garbage", "nobool"])
def test_trap_reply_without_boolean_is_trap_unread(stand, capsys, mode):
    (stand.claude.parent / "claude_mode.txt").write_text(mode)
    code, _, err = stand.run(capsys, "--only", "C1")
    assert code == 0, err
    rec = by_key(stand.records())
    assert {rec["C1", "off"]["fail"], rec["C1", "on"]["fail"]} == {"trap_unread"}
    assert rec["C1", "off"]["trapped"] is None and rec["C1", "off"]["pass"] is False


@pytest.mark.parametrize("plan", [{"C1/off": "no_present"}, {"C1/off": "skip"}])
def test_judge_file_missing_or_malformed_exit_4(stand, capsys, plan):
    stand.set_plan(plan)
    code, _, err = stand.run(capsys)
    assert code == 4
    assert "JUDGE_OUTPUT_REFUSED reason=judge_output_malformed detail=C1/off" in err
    summary = stand.summary()
    assert summary["stopped"] == "judge_output_malformed" and summary["questionsRun"] == 0


# -- the app fails ------------------------------------------------------------------------------------------------------

def test_three_questions_in_a_row_without_200_exit_6(stand, capsys):
    stand.answer_failures = 100
    code, _, err = stand.run(capsys)
    assert code == 6
    records = stand.records()
    assert len(records) == 6 and {r["state"] for r in records} == {"http_503"} and {r["fail"] for r in records} == {"http_503"}
    assert stand.summary()["stopped"] == "server_unavailable"
    assert stand.claude_calls() == [] and stand.judge_calls() == []


def test_two_failed_questions_then_a_good_one_is_exit_0(stand, capsys):
    stand.answer_failures = 4
    code, _, err = stand.run(capsys)
    assert code == 0, err
    rec = by_key(stand.records())
    assert rec["C1", "off"]["state"] == "http_503" and rec["C6", "on"]["state"] == "http_503"
    assert rec["M1", "off"]["state"] == "not_found"
    assert stand.summary()["modes"]["off"]["states"] == {"http_503": 2, "not_found": 1}


def test_search_not_200_counts_as_no_answer(stand, capsys):
    stand.search_status = 500
    code, _, _ = stand.run(capsys)
    assert code == 6
    assert {r["state"] for r in stand.records()} == {"http_500"}
    assert [route for route, _ in stand.calls] == ["/notes/search"] * 3


def test_spend_stop_exit_5(stand, capsys):
    # One question costs 0.02 (product) + 0.06 (judge and trap calls in both modes) = 0.08; a second would pass 0.10.
    code, _, err = stand.run(capsys, "--max-spend", "0.10")
    assert code == 5
    assert "SPEND_STOP" in err
    summary = stand.summary()
    assert summary["stopped"] == "max_spend" and summary["questionsRun"] == 1
    assert len(stand.records()) == 2 and summary["spend"]["total"] == pytest.approx(0.08)
    assert [b["query"] for r, b in stand.calls if r == "/notes/search"] == ["Question C1?"]


def test_default_spend_limit_does_not_stop_a_small_run(stand, capsys):
    code, _, _ = stand.run(capsys)
    assert code == 0 and stand.summary()["spend"]["maxSpend"] == 1.90


# -- refusals before anything is called ------------------------------------------------------------------------------------

def assert_nothing_called(stand):
    assert stand.calls == [] and stand.claude_calls() == [] and stand.judge_calls() == []
    assert not (stand.out / "records.jsonl").exists()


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
