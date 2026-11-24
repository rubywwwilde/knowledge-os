"""Selftest of the SPEC-017 acceptance tools, loopback only: no product, no host, no real model.

Tests `replay_provider.py`, the SPEC-017 options of `speech_controlled_provider.py` (and that its earlier modes still
answer), the verdict functions of `check_t021_criteria.py` on synthetic facts and logs, and the tally of
`check_t021_transport.py`. Prints one line per check and a final JSON line; exit 1 on a failure.

    python scenarios/check_t021_selftest.py --old-source OLD_SOURCE_DIR

`--old-source` (required: the frozen copy of the module's `src/` taken before T-021's first edit, kept outside the
repository) checks that the controlled provider's minimal local answer passes the old, unchanged fragment
validator, and the source-tree digest method; its digest is printed.
"""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from time import monotonic

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
FAILED = []


def check(name, ok, **fields):
    if not ok:
        FAILED.append(name)
    print(json.dumps({"selftest": name, "verdict": "pass" if ok else "FAIL", **fields}, default=str), flush=True)


class Upstream:
    """A fake model: answers by the request's schema; remembers how many requests it got, never the text."""
    def __init__(self, fail=False):
        self.requests = 0
        self.fail = fail
        owner = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                owner.requests += 1
                owner.auth = self.headers.get("Authorization")
                if owner.fail:
                    self.connection.close()
                    return
                request = json.loads(raw)
                props = request["response_format"]["json_schema"]["schema"].get("properties", {})
                if "fragments" in props:
                    answer = {"fragments": [fragment("One"), fragment("Two")]}
                elif "sections" in props:
                    answer = {"sections": [{"start": 1, "title": "One", "summary": "S", "credits": [], "claims": [],
                                            "keywords": ["k"]}]}
                else:
                    answer = {"synthesis": {"overview": [{"statement": "a", "candidates": ["o1"], "kind": None}],
                                            "outcomes": []}, "chapters": [], "tags": []}
                body = json.dumps({"id": "chatcmpl-selftest", "created": 1700000000 + owner.requests, "choices": [{
                    "index": 0, "finish_reason": "stop", "message": {"role": "assistant",
                                                                     "content": json.dumps(answer)}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def fragment(title, summary="A summary"):
    return {"start": 1, "title": title, "summary": summary, "credits": [], "claims": [], "concepts": [], "mentions": [],
            "time_cues": [], "passages": [], "signals": []}


def request_body(schema_props, user="candidate rows", system="instructions", model="gpt-6.1-terra"):
    return json.dumps({"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                       "response_format": {"type": "json_schema", "json_schema": {"name": "result", "strict": True, "schema": {
                           "type": "object", "properties": schema_props}}}}).encode()


FRAGMENTS = {"fragments": {"type": "array", "items": {"type": "object", "properties": {
    key: {"type": "array", "items": {"type": "object", "properties": {}}} if key not in ("start", "title", "summary") else
    ({"type": "integer"} if key == "start" else {"type": "string", "minLength": 1, "maxLength": 100})
    for key in fragment("x")}}}}
SECTIONS = {"sections": {"type": "array", "items": {"type": "object", "properties": {}}}}
FINAL = {"synthesis": {"type": "object", "properties": {}}, "chapters": {"type": "array", "items": {
    "type": "object", "properties": {"title": {"type": "string"}}}}, "tags": {"type": "array", "items": {"type": "string"}}}


def post(base, raw):
    target = base.replace("http://", "").split("/")[0]
    host, port = target.split(":")
    connection = http.client.HTTPConnection(host, int(port), timeout=20)
    try:
        connection.request("POST", "/v1/chat/completions", raw, {"Content-Type": "application/json"})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def spawn(command, env=None):
    process = subprocess.Popen(command, stdout=subprocess.PIPE, text=True, cwd=str(HERE), env={**os.environ, **(env or {})})
    return process, json.loads(process.stdout.readline())["base_url"]


def fragments_of(payload):
    return json.loads(json.loads(payload)["choices"][0]["message"]["content"])


def test_replay(folder):
    upstream = Upstream()
    key = "SELFTEST-KEY-VALUE-123"
    recording, counts = folder / "r.jsonl", folder / "rc.json"
    process, base = spawn([sys.executable, "-B", str(HERE / "replay_provider.py"), "record", upstream.url, str(recording),
                           "--counts", str(counts)], {"OPENAI_API_KEY": key})
    a, b = request_body(FRAGMENTS, user="one"), request_body(FRAGMENTS, user="two")
    got = [post(base, raw) for raw in (a, a, b)]
    process.terminate(); process.wait()
    lines = [json.loads(l) for l in recording.read_text().splitlines()]
    text = recording.read_text()
    check("replay:record_lines_exact_keys", all(list(l) == ["request_sha256", "occurrence", "status", "body"] for l in lines) and len(lines) == 3)
    check("replay:occurrences_and_digests", [(l["request_sha256"][:8], l["occurrence"]) for l in lines] ==
          [(hashlib.sha256(a).hexdigest()[:8], 1), (hashlib.sha256(a).hexdigest()[:8], 2), (hashlib.sha256(b).hexdigest()[:8], 1)])
    check("replay:id_created_finish_reason_kept", [l["body"]["id"] for l in lines] == ["chatcmpl-selftest"] * 3
          and [l["body"]["created"] for l in lines] == [1700000001, 1700000002, 1700000003]
          and lines[0]["body"]["choices"][0]["finish_reason"] == "stop")
    check("replay:nothing_else_recorded", key not in text and upstream.url not in text and "instructions" not in text
          and "candidate rows" not in text and "Authorization" not in text and upstream.auth == "Bearer " + key,
          upstream_got_key=upstream.auth == "Bearer " + key)
    check("replay:refuses_nonempty_without_append", subprocess.run(
        [sys.executable, "-B", str(HERE / "replay_provider.py"), "record", upstream.url, str(recording)],
        capture_output=True).returncode != 0)
    rcounts = json.loads(counts.read_text())
    check("replay:record_counts", rcounts == {"mode": "record", "requests": 3, "recorded": 3, "upstream_errors": 0}, counts=rcounts)
    upstream.close()
    # replay
    counts2 = folder / "pc.json"
    process, base = spawn([sys.executable, "-B", str(HERE / "replay_provider.py"), "replay", str(recording), "--counts", str(counts2)])
    first, second, third = post(base, a), post(base, a), post(base, b)
    extra_same, unknown = post(base, a), post(base, request_body(FRAGMENTS, user="never recorded"))
    changed_model = post(base, request_body(FRAGMENTS, user="one", model="another-model"))
    process.terminate(); process.wait()
    check("replay:nth_occurrence_served", (first[1] == got[0][1] or json.loads(first[1]) == json.loads(got[0][1]))
          and json.loads(second[1])["created"] == 1700000002 and json.loads(third[1])["created"] == 1700000003
          and first[0] == second[0] == third[0] == 200, created=[json.loads(x[1])["created"] for x in (first, second, third)])
    check("replay:unknown_is_503_and_counted", unknown[0] == 503 and extra_same[0] == 503 and changed_model[0] == 503)
    pc = json.loads(counts2.read_text())
    check("replay:counts_only_digests_and_numbers", pc["requests"] == 6 and pc["served"] == 3 and pc["unknown"] == 3
          and all(set(u) == {"request_sha256", "occurrence"} for u in pc["unknown_requests"]), counts=pc["served"])
    dead = Upstream(fail=True)
    process, base = spawn([sys.executable, "-B", str(HERE / "replay_provider.py"), "record", dead.url, str(folder / "d.jsonl")])
    status = post(base, a)[0]
    process.terminate(); process.wait()
    dead.close()
    check("replay:unreachable_upstream_502_records_nothing", status == 502 and not (folder / "d.jsonl").exists() or
          (folder / "d.jsonl").read_text() == "")


def counts_of(path):
    return [json.loads(l) for l in Path(path).read_text().splitlines()] if Path(path).exists() else []


def controlled(folder, name, upstream, *options):
    counts = folder / f"{name}.jsonl"
    command = [sys.executable, "-B", str(HERE / "speech_controlled_provider.py"), "--counts", str(counts), *map(str, options)]
    process, base = spawn(command)
    return process, base, counts


def test_controlled(folder, old_source):
    up = Upstream()
    discovery = lambda user="rows", system="s": request_body(FRAGMENTS, user=user, system=system)
    summary = lambda payload: fragments_of(payload)["fragments"][0]["summary"]
    # invalid by request number: 2 only
    process, base, counts = controlled(folder, "n2", up, "--mode", "discovery", "--upstream", up.url, "--invalid-discovery-from", 2)
    out = [post(base, discovery(f"w{i}")) for i in (1, 2, 3)]
    process.terminate(); process.wait()
    check("controlled:invalid_by_number_once", [summary(o[1]) for o in out] == ["A summary", " ", "A summary"]
          and [r["action"] for r in counts_of(counts)] == ["unchanged", "invalid_by_number", "unchanged"]
          and [r["shape_request"] for r in counts_of(counts)] == [1, 2, 3], actions=[r["action"] for r in counts_of(counts)])
    # every later
    process, base, counts = controlled(folder, "every", up, "--mode", "discovery", "--upstream", up.url,
                                       "--invalid-discovery-from", 2, "--invalid-discovery-count", 0)
    out = [post(base, discovery(f"w{i}")) for i in (1, 2, 3, 4)]
    process.terminate(); process.wait()
    check("controlled:invalid_every_later", [summary(o[1]) for o in out] == ["A summary", " ", " ", " "])
    # by user digest, two times; retry has another system text, a part another user message
    user = "the window rows"
    digest = hashlib.sha256(user.encode()).hexdigest()
    process, base, counts = controlled(folder, "user", up, "--mode", "discovery", "--upstream", up.url,
                                       "--invalid-user-sha256", digest, "--invalid-user-times", 2)
    out = [post(base, discovery(user, "first system")), post(base, discovery(user, "retry system + hint")),
           post(base, discovery(user, "retry again")), post(base, discovery("a part of the window", "first system"))]
    process.terminate(); process.wait()
    check("controlled:invalid_by_user_digest_twice", [summary(o[1]) for o in out] == [" ", " ", "A summary", "A summary"]
          and [r["user_occurrence"] for r in counts_of(counts)] == [1, 2, 3, 1]
          and all(len(r["user_sha256"]) == 64 for r in counts_of(counts)))
    # sections: title
    process, base, counts = controlled(folder, "sec", up, "--mode", "discovery", "--upstream", up.url, "--invalid-discovery-from", 1)
    status, payload = post(base, request_body(SECTIONS, user="x"))
    process.terminate(); process.wait()
    check("controlled:pdf_sections_title_blank", json.loads(json.loads(payload)["choices"][0]["message"]["content"])["sections"][0]["title"] == " ")
    # length discovery / final
    process, base, counts = controlled(folder, "len", up, "--mode", "discovery", "--upstream", up.url,
                                       "--length-discovery", 2, "--length-final", 2)
    d1, d2 = post(base, discovery("a")), post(base, discovery("b"))
    f1, f2 = post(base, request_body(FINAL)), post(base, request_body(FINAL))
    process.terminate(); process.wait()
    cut = json.loads(d2[1])["choices"][0]
    check("controlled:length_finish_by_number", json.loads(d1[1])["choices"][0]["finish_reason"] == "stop"
          and cut["finish_reason"] == "length" and not _parses(cut["message"]["content"])
          and json.loads(f1[1])["choices"][0]["finish_reason"] == "stop"
          and json.loads(f2[1])["choices"][0]["finish_reason"] == "length"
          and [r["action"] for r in counts_of(counts)] == ["unchanged", "length_discovery", "unchanged", "length_final"])
    # drops
    process, base, counts = controlled(folder, "drop", up, "--mode", "discovery", "--upstream", up.url, "--drop-requests", "2,3")
    results = []
    for i in range(1, 5):
        try:
            results.append(post(base, discovery(f"w{i}"))[0])
        except (http.client.HTTPException, OSError):
            results.append("closed")
    process.terminate(); process.wait()
    check("controlled:dropped_connections", results == [200, "closed", "closed", 200]
          and [r["action"] for r in counts_of(counts)] == ["unchanged", "dropped", "dropped", "unchanged"], results=results)
    # delay
    process, base, counts = controlled(folder, "delay", up, "--mode", "discovery", "--upstream", up.url, "--delay", 0.4)
    started = monotonic(); post(base, discovery("x")); took = monotonic() - started
    process.terminate(); process.wait()
    check("controlled:delay", took >= 0.4, seconds=round(took, 2))
    up.close()
    # local discovery
    process, base, counts = controlled(folder, "local", None, "--mode", "local-discovery")
    first, again, other = post(base, discovery("same")), post(base, discovery("same")), post(base, request_body(FINAL))
    process.terminate(); process.wait()
    one = fragments_of(first[1])["fragments"][0]
    check("controlled:local_invalid_then_valid", one["summary"] == " " and fragments_of(again[1])["fragments"][0]["summary"] != " "
          and one["start"] == 1 and one["credits"] == [] and one["signals"] == [] and other[0] == 503
          and [r["action"] for r in counts_of(counts)] == ["local_invalid", "local_valid", "local_503"])
    # earlier modes still answer
    up = Upstream()
    process, base, counts = controlled(folder, "over", up, "--mode", "over-cap-overview", "--upstream", up.url)
    status, payload = post(base, request_body(FINAL))
    process.terminate(); process.wait()
    rows = json.loads(json.loads(payload)["choices"][0]["message"]["content"])["synthesis"]["overview"]
    check("controlled:earlier_mode_over_cap_overview_works", status == 200 and len(rows) == 5 and counts_of(counts)[0]["shape"] == "final")
    process, base, counts = controlled(folder, "pass", up, "--mode", "passthrough", "--upstream", up.url)
    status, payload = post(base, discovery("p"))
    process.terminate(); process.wait()
    check("controlled:earlier_mode_passthrough_works", status == 200 and summary(payload) == "A summary")
    process, base, counts = controlled(folder, "unav", None, "--mode", "unavailable")
    status = post(base, discovery("u"))[0]
    process.terminate(); process.wait()
    check("controlled:earlier_mode_unavailable_works", status == 503)
    up.close()
    # the old, frozen validator accepts the minimal local answer
    if old_source and Path(old_source).is_dir():
        sys.path.insert(0, str(HERE))
        import speech_controlled_provider as scp
        schema = {"properties": {"fragments": {"items": {"properties": _old_properties(old_source)}}}}
        answer = scp.minimal_answer(schema, valid=True)
        run = subprocess.run([str(HERE.parent / ".venv/bin/python"), "-B", "-c", (
            "import json,sys\nfrom memory_os.text_fragments import _valid_entry\n"
            "e=json.loads(sys.stdin.read())\nprint(json.dumps([_valid_entry(e['v']), _valid_entry(e['i'])]))")],
            input=json.dumps({"v": answer["fragments"][0], "i": scp.minimal_answer(schema, valid=False)["fragments"][0]}),
            capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(old_source)}, cwd=str(folder))
        check("controlled:minimal_answer_valid_and_blank_invalid_for_the_old_validator",
              run.returncode == 0 and json.loads(run.stdout) == [True, False], out=run.stdout.strip()[:40], err=run.stderr.strip()[-120:])
    else:
        check("controlled:minimal_answer_vs_old_validator", True, skipped="no --old-source")


def _old_properties(old_source):
    run = subprocess.run([str(HERE.parent / ".venv/bin/python"), "-B", "-c",
                          "import json\nfrom memory_os.text_fragments import FRAGMENT_SCHEMA\n"
                          "print(json.dumps(FRAGMENT_SCHEMA['properties']['fragments']['items']['properties']))"],
                         capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(old_source)})
    return json.loads(run.stdout)


def _parses(text):
    try:
        json.loads(text)
        return True
    except ValueError:
        return False


def row(block, **fields):
    return {"block": block, **fields}


def synthetic_log(k, windows=6, window=5, family="fragments"):
    rows = []
    for w in range(1, windows + 1):
        rows.append(row("SECTION_MODEL_REQUEST", phase="discovery", window=w, candidates=256))
    if k >= 1:
        rows.append(row("SECTION_RECORD_REJECTED", phase="discovery", window=window, record=1,
                        check="fragment_fields" if family == "fragments" else "metadata",
                        field="summary" if family == "fragments" else "title", rule="blank"))
        rows.append(row("SECTION_MODEL_RETRY", call=9, phase="discovery", window=window, candidates=256, source_characters=1,
                        reason="section_map_invalid", check="fragment_fields", attempt=2))
        rows.append(row("SECTION_MODEL_REQUEST", phase="discovery", window=window, candidates=256, attempt=2))
    if k == 2:
        rows.append(row("SECTION_WINDOW_SPLIT", phase="discovery", window=window, candidates=256, split_after=128,
                        reason="section_map_invalid"))
        rows.append(row("SECTION_MODEL_REQUEST", phase="discovery", window=window, candidates=128, part=1))
        rows.append(row("SECTION_MODEL_REQUEST", phase="discovery", window=window, candidates=128, part=2))
        rows.append(row("SECTION_WINDOW_PREPARED", phase="discovery", window=window, part=1, stream_start=0, stream_end=500, candidates=128))
        rows.append(row("SECTION_WINDOW_PREPARED", phase="discovery", window=window, part=2, stream_start=500, stream_end=900, candidates=128))
        rows.append(row("SECTION_WINDOW_VALIDATED", phase="discovery", window=window, part=1, fragments=1))
        rows.append(row("SECTION_WINDOW_VALIDATED", phase="discovery", window=window, part=2, fragments=2))
    return rows


def test_verdicts(old_source):
    sys.path.insert(0, str(HERE))
    import check_t021_criteria as c
    base = {"describe": ["done", "described"], "provider_discovery": 7, "recognition_rows": 0, "kept_equal": True,
            "guide_version": 2, "final": True, "provider_requests": 7, "result": None}
    rows1 = synthetic_log(1)
    f1 = {**base, "rows": rows1, "story": c.story(rows1)}
    check("verdict:k1_passes", c.check_k(f1, 1)[0])
    check("verdict:k1_fails_without_retry_request", not c.check_k({**f1, "provider_discovery": 6, "story": c.story(rows1[:-1])}, 1)[0])
    check("verdict:k1_fails_on_wrong_field", not c.check_k({**f1, "rows": [dict(r, field="title") if r["block"] == "SECTION_RECORD_REJECTED" else r for r in rows1],
                                                       "story": c.story([dict(r, field="title") if r["block"] == "SECTION_RECORD_REJECTED" else r for r in rows1])}, 1)[0])
    rows2 = synthetic_log(2)
    f2 = {**base, "rows": rows2, "story": c.story(rows2), "provider_discovery": 9}
    check("verdict:k2_passes_with_exact_split", c.check_k(f2, 2)[0], parts=c.split_parts_ok(rows2, 5))
    bad = [dict(r, candidates=100) if r.get("part") == 2 and r["block"] == "SECTION_MODEL_REQUEST" else r for r in rows2]
    check("verdict:k2_fails_on_uneven_split", not c.check_k({**f2, "rows": bad, "story": c.story(bad)}, 2)[0])
    gap = [dict(r, stream_start=501) if r["block"] == "SECTION_WINDOW_PREPARED" and r.get("part") == 2 else r for r in rows2]
    check("verdict:k2_fails_on_gap_between_parts", not c.check_k({**f2, "rows": gap, "story": c.story(gap)}, 2)[0])
    pdf = synthetic_log(1, windows=3, window=1, family="sections")
    check("verdict:pdf_title_blank", c.check_k({**base, "rows": pdf, "story": c.story(pdf), "provider_discovery": 4}, 1, window=1, family="sections")[0])
    every = [row("SECTION_MODEL_REQUEST", phase="discovery", window=w, candidates=256) for w in (1, 2, 3, 4)] + [
        row("SECTION_MODEL_REQUEST", phase="discovery", window=5, candidates=256, part=p) for p in (None, None, 1, 1)]
    fe = {**base, "describe": ["failed", "section_map_invalid"], "rows": every, "story": c.story(every), "provider_discovery": 8, "guide_version": None}
    check("verdict:every_passes_four_requests_for_window_5", c.check_every(fe)[0])
    check("verdict:every_fails_on_a_fifth", not c.check_every({**fe, "provider_discovery": 9})[0])
    tr = synthetic_log(0) + [row("SECTION_RECORD_REJECTED", phase="discovery", window=5, record=0, check="answer_truncated", field="answer", rule="truncated"),
                              row("SECTION_WINDOW_SPLIT", phase="discovery", window=5, candidates=256, split_after=128, reason="model_answer_truncated"),
                              row("SECTION_MODEL_REQUEST", phase="discovery", window=5, candidates=128, part=1),
                              row("SECTION_MODEL_REQUEST", phase="discovery", window=5, candidates=128, part=2)]
    ft = {**base, "rows": tr, "story": c.story(tr)}
    check("verdict:truncated_discovery_passes", c.check_truncated_discovery(ft)[0])
    check("verdict:truncated_discovery_fails_if_same_size_retry", not c.check_truncated_discovery(
        {**ft, "rows": tr + [row("SECTION_MODEL_RETRY", window=5, reason="section_map_invalid")]})[0])
    tf = {**base, "describe": ["failed", "model_answer_truncated"], "result": {"ok": True, "describe": {"reason": "model_answer_truncated"}}}
    check("verdict:truncated_final", c.check_truncated_final(tf)[0] and not c.check_truncated_final({**tf, "kept_equal": False})[0])
    budget_rows = [row("SECTION_MODEL_REQUEST", phase="discovery", window=i, candidates=1) for i in range(128)] + [
        row("DESCRIPTION_FAILED", reason="model_budget"), row("RESULT_COMMITTED", step="describe", outcome="failed", reason="model_budget", ms=900)]
    fb = {**base, "describe": ["failed", "model_budget"], "rows": budget_rows, "story": c.story(budget_rows), "provider_requests": 128, "guide_version": None}
    check("verdict:budget_128", c.check_budget(fb)[0] and not c.check_budget({**fb, "provider_requests": 129})[0])
    late = [r if r["block"] != "RESULT_COMMITTED" else dict(r, ms=1_203_000) for r in budget_rows]
    check("verdict:deadline_within_5s", c.check_budget({**fb, "rows": late, "story": c.story(late)}, deadline=True)[0]
          and not c.check_budget({**fb, "rows": [dict(r, ms=1_206_000) if r["block"] == "RESULT_COMMITTED" else r for r in budget_rows],
                                  "story": c.story([dict(r, ms=1_206_000) if r["block"] == "RESULT_COMMITTED" else r for r in budget_rows])}, deadline=True)[0])
    retry = [row("SECTION_MODEL_RETRY", reason="model_unreachable")]
    one = {**base, "provider_requests": 8, "story": c.story(retry)}
    two = {**base, "describe": ["failed", "model_unreachable"], "provider_requests": 3, "story": c.story(retry), "kept_equal": True}
    check("verdict:drops", c.check_drops(7, one, two)[0] and not c.check_drops(7, {**one, "provider_requests": 9}, two)[0]
          and not c.check_drops(7, one, {**two, "provider_requests": 4})[0])
    check("verdict:missing_event_keys_found", c.check_new_event_keys([row("SECTION_WINDOW_SPLIT", phase="discovery", window=1)])
          and not c.check_new_event_keys(rows2 + [row("SECTION_RECORD_REJECTED", phase="discovery", window=1, record=1, check="x", field="y", rule="z")]))
    phrases = c.distinctive_phrases(["alpha beta gamma delta epsilon zeta eta theta " * 40], 10)
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "log").write_text("nothing but counts here")
        (Path(d) / "leak").write_text("x " + phrases[3].upper().replace(" ", "\n  ") + " y")
        found = c.leaks([Path(d) / "log", Path(d) / "leak"], phrases)
    check("verdict:leak_search_finds_case_and_whitespace_variants", len(phrases) == 10 and list(found) and all(v == [str(Path(d) / "leak")] for v in found.values()))
    if old_source and Path(old_source).is_dir():
        digest = c.source_tree_digest(Path(old_source))
        check("verdict:source_tree_digest_method", len(digest) == 64 and c.old_code_check(Path(old_source), digest)
              and not c.old_code_check(Path(old_source), "0" * 64), digest=digest)
    import check_t021_transport as tr_
    check("transport:tally", tr_.tally([None, None, ("model_unreachable", "exit_ok", "reset"), ("model_unreachable", "signal_alarm", None)])
          == {"answers": 2, "signal_alarm": 1, "exit_error": 0, "unreachable_without_transport_error": 1,
              "reasons": {"model_unreachable": 2}, "child_end": {"exit_ok": 1, "signal_alarm": 1}})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--old-source", type=Path, required=True,
                        help="the frozen copy of the module's src/ taken before T-021's first edit (outside the repository)")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        test_replay(folder)
        test_controlled(folder, args.old_source)
    test_verdicts(args.old_source)
    print(json.dumps({"failed": FAILED}))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
