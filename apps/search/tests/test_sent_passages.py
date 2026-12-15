"""`scenarios/sent_passages.py` (SPEC-068 Amendment 1, AC-14): a fake app on loopback, invented notes, no model."""
import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scenarios" / "sent_passages.py"
spec = importlib.util.spec_from_file_location("sent_passages", SCRIPT)
sp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sp)


def unit(uid, rank, score=0.5, **extra):
    return {"unitId": uid, "rank": rank, "score": score, **extra}


def note(cid, units, kind="document"):
    return {"contentId": cid, "kind": kind, "units": units}


def answers():
    """Per question: the fake app's answer. q1 has a speech unit and a media note's unit among its first 8 units."""
    many = [note(f"n{i}", [unit(f"u{i}", i + 3)]) for i in range(3, 12)]
    return {
        "q1": {"notes": [note("n1", [unit("a", 1, family="speech"), unit("b", 2)]),
                         note("rec", [unit("t", 3)], kind="media"),
                         note("n2", [unit("c", 4, anchor="speech-s0004"), unit("d", 5)])] + many[:6],
               "index": {"complete": True}},
        "q2": {"notes": [note("n1", [unit("a", 1)]), note("n2", [unit("b", 2)])], "index": {"complete": True}},
    }


class Handler(BaseHTTPRequestHandler):
    table: dict = {}
    seen: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        type(self).seen.append((self.path, body))
        answer = type(self).table.get(body["query"])
        data = json.dumps(answer or {}).encode()
        self.send_response(200 if answer is not None else 503)
        self.send_header("x-operation-id", "op-" + body["query"])
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def app():
    handler = type("H", (Handler,), {"table": {}, "seen": []})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield handler, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def make_set(tmp_path, ids=("q1", "q2")):
    path = tmp_path / "set.toml"
    path.write_text("".join(f'[[questions]]\nid = "{i}"\ntext = "{i}"\n' for i in ids), encoding="utf-8")
    return path


def run(tmp_path, server, out, *extra):
    return sp.main(["--server", server, "--set", str(make_set(tmp_path)), "--out", str(out), *extra])


def test_sent_units_skip_speech_and_media_when_transcripts_may_not_go():
    result = answers()["q1"]
    assert sp.sent_units(result, False) == ["n1:b", "n2:d", "n3:u3", "n4:u4", "n5:u5", "n6:u6", "n7:u7", "n8:u8"]
    with_all = sp.sent_units(result, True)
    assert with_all[:4] == ["n1:a", "n1:b", "rec:t", "n2:c"] and len(with_all) == 8


def test_run_writes_one_line_per_question_with_the_request_of_the_runner(tmp_path, app, capsys):
    handler, server = app
    handler.table.update(answers())
    out = tmp_path / "now.jsonl"
    assert run(tmp_path, server, out) == 0
    assert all(path == "/notes/search" and body["limit"] == 8 and body["unitsPerNote"] == 3 for path, body in handler.seen)
    lines = [json.loads(row) for row in out.read_text().splitlines()]
    assert [line["question"] for line in lines] == ["q1", "q2"]
    assert lines[0]["sent"][:2] == ["n1:b", "n2:d"] and "rec:t" not in lines[0]["sent"]
    assert lines[0]["complete"] is True and lines[0]["operationId"] == "op-q1"


def line(qid, sent, units):
    return {"question": qid, "sent": sent, "units": {k: {"score": v, "rank": n} for n, (k, v) in enumerate(units.items(), 1)}}


def test_compare_lists_exactly_the_differing_sets_and_marks_each_pair():
    before = [line("same", ["n1:a", "n2:b"], {"n1:a": 0.5, "n2:b": 0.4}),
              line("moved", ["n1:a", "n2:b"], {"n1:a": 0.5, "n2:b": 0.4, "n3:c": 0.3}),
              line("rescored", ["n1:a"], {"n1:a": 0.5}),
              line("gone", ["n1:a"], {"n1:a": 0.5})]
    now = [line("same", ["n2:b", "n1:a"], {"n2:b": 0.4, "n1:a": 0.5}),
           line("moved", ["n1:a", "n1:x", "n3:c", "n9:y"], {"n1:a": 0.5, "n1:x": 0.2, "n3:c": 0.3, "n9:y": 0.1}),
           line("rescored", ["n1:a", "n1:x"], {"n1:a": 0.6, "n1:x": 0.1}),
           line("new", [], {})]
    report = sp.compare(before, now)
    assert [d["question"] for d in report["differing"]] == ["moved", "rescored"]
    moved, rescored = report["differing"]
    assert moved["left"] == ["n2:b"] and moved["comparable"] is True
    assert moved["came"] == {"n1:x": "beyond_cap", "n3:c": "present", "n9:y": "unknown"}
    assert rescored["comparable"] is False
    assert report["onlyBefore"] == ["gone"] and report["onlyNow"] == ["new"]


def test_compare_through_the_app_and_the_files(tmp_path, app, capsys):
    handler, server = app
    handler.table.update(answers())
    before = tmp_path / "before.jsonl"
    assert run(tmp_path, server, before) == 0
    capsys.readouterr()
    changed = answers()
    changed["q2"]["notes"].append(note("n3", [unit("e", 3)]))
    handler.table.update(changed)
    assert run(tmp_path, server, tmp_path / "now.jsonl", "--compare", str(before)) == 0
    report = json.loads(capsys.readouterr().out)
    assert [d["question"] for d in report["differing"]] == ["q2"]
    assert report["differing"][0]["came"] == {"n3:e": "unknown"} and report["differing"][0]["comparable"] is True


def test_an_incomplete_answer_and_a_failed_question_set_the_exit_code(tmp_path, app, capsys):
    handler, server = app
    table = answers()
    table["q2"]["index"] = {"complete": False}
    handler.table.update(table)
    assert run(tmp_path, server, tmp_path / "a.jsonl") == 4
    assert "SENT_PASSAGES_INCOMPLETE question=q2" in capsys.readouterr().err
    del handler.table["q1"]
    assert run(tmp_path, server, tmp_path / "b.jsonl") == 3
    assert "SENT_PASSAGES_FAILED question=q1 status=503" in capsys.readouterr().err


def test_refused_input_asks_nothing(tmp_path, app, capsys):
    handler, server = app
    assert sp.main(["--server", server, "--set", str(tmp_path / "none.toml"), "--out", str(tmp_path / "o.jsonl")]) == 2
    assert "reason=set_unreadable" in capsys.readouterr().err
    assert run(tmp_path, server, tmp_path / "o.jsonl", "--transcripts", "maybe") == 2
    assert run(tmp_path, server, tmp_path / "o.jsonl", "--compare", str(tmp_path / "missing.jsonl")) == 2
    assert handler.seen == []
