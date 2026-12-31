"""The child's HTTP contract `kos-search/1`: the ready line, the routes, the errors, the log (SPEC-063 AC-2, AC-15)."""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import time

from support import COMMAND, Child, content_id, note_id, plain_note, FIXTURES

LOG_LINE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} \[IMP:\d+\]\[[a-z_]{1,32}\]\[[A-Z_]{1,32}\]( [a-z_0-9]+=\S+)*$")


def test_serve_says_ready_once_on_stdout_and_nothing_else(child):
    instance = child()
    assert instance.ready["ready"] is True and instance.ready["contract"] == "kos-search/1"
    assert instance.ready["url"].startswith("http://127.0.0.1:") and instance.ready["pid"] == instance.process.pid
    status, body = instance.call("GET", "/v1/status")
    assert status == 200 and body["contract"] == "kos-search/1" and body["vectors"] == {"state": "not_configured", "reason": "model_not_configured"} and body["reranker"] == {"state": "not_configured", "reason": "model_not_configured"}
    assert body["index"] == {"notes": 0, "units": 0, "cards": 0, "pending_vectors": 0}
    assert (body["index_version"], body["cut_version"]) == (2, 16)
    assert instance.stop() == 0
    assert instance.process.stdout.read() == ""


def test_one_content_gives_its_row_the_passages_without_a_vector_and_the_vector_job(child):
    instance = child()
    cid = content_id("one")
    raw = plain_note("text", "# Pier\n\nThe lantern stands on the pier.\n", topic="Pier lantern")
    instance.put_note(cid, raw, epoch=1)
    status, body = instance.call("GET", f"/v1/notes?content_id={cid}")
    assert status == 200 and body["next"] is None and body["vectors"]["state"] == "not_configured"
    assert [n["note_content_id"] for n in body["notes"]] == [note_id(raw)] and body["notes"][0]["without_vector"] >= 1
    assert instance.call("GET", f"/v1/notes?content_id={content_id('two')}")[1]["notes"] == []
    assert instance.call("GET", "/v1/notes?content_id=nope")[0] == 400
    assert "without_vector" not in instance.call("GET", "/v1/notes")[1]["notes"][0]
    # One passage of two given a vector: one is left; both: none.
    database = sqlite3.connect(instance.dir / "index.sqlite3", timeout=30)
    docs = [row[0] for row in database.execute("SELECT doc FROM docs WHERE vec = 0 ORDER BY doc")]
    assert len(docs) >= 2
    count = lambda: instance.call("GET", f"/v1/notes?content_id={cid}")[1]["notes"][0]["without_vector"]
    total = count()
    assert total == len(docs)
    database.execute("UPDATE docs SET vec = 1 WHERE doc = ?", (docs[0],)); database.commit()
    assert count() == total - 1
    database.execute("UPDATE docs SET vec = 1"); database.commit()
    assert count() == 0
    database.close()
    instance.stop()


def test_serve_without_a_token_exits_2_and_a_second_server_on_the_index_exits_3(tmp_path):
    env = {"PATH": "/usr/bin:/bin", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    done = subprocess.run([*COMMAND, "serve", "--index", str(tmp_path / "i")], env=env, capture_output=True, timeout=60)
    assert done.returncode == 2 and done.stdout == b""
    first = Child(tmp_path / "j")
    first.wait_ready()
    second = subprocess.run([*COMMAND, "serve", "--index", str(tmp_path / "j")], env={**env, "KOS_SEARCH_TOKEN": "k" * 40},
                            capture_output=True, timeout=60)
    assert second.returncode == 3
    prepared = subprocess.run([*COMMAND, "prepare", "--index", str(tmp_path / "j")], env=env, capture_output=True, timeout=60)
    assert prepared.returncode == 3
    first.stop()


def test_prepare_creates_opens_and_empties_on_another_cut_version(tmp_path):
    env = {"PATH": "/usr/bin:/bin", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}

    def run():
        done = subprocess.run([*COMMAND, "prepare", "--index", str(tmp_path / "p")], env=env, capture_output=True, timeout=60, text=True)
        assert done.returncode == 0 and done.stdout == ""
        return done.stderr

    assert "action=created" in run()
    import sqlite3

    database = sqlite3.connect(tmp_path / "p" / "index.sqlite3")
    database.execute("UPDATE meta SET value = '99' WHERE key = 'cut_version'")
    database.commit()
    database.close()
    assert "action=emptied reason=cut_version" in run()
    assert "action=opened" in run()


def test_replay_repairs_missing_history_without_promoting_old_versions_or_bypassing_trash(child):
    instance = child()
    cid = content_id("superseded plan")
    instance.put_note(cid, plain_note("text", "# Plan\n\nThe crane budget was 314 tokens.\n"))

    def replay(ids, trash=False):
        return instance.call("PUT", "/v1/holders", {"contents": [{
            "content_id": cid, "file_ids": ["other"], "history_file_ids": ids, "in_trash": trash
        }]})

    def found(file_id, versions="all"):
        result = instance.search("crane budget 314", versions=versions, filters={"file_ids": [file_id]})
        return [n["contentId"] for n in result["notes"]]

    assert found("plan") == []
    for bad in ("plan", [None], [""], ["x" * 201]):
        assert replay(bad)[0] == 400
    for _ in range(2):
        assert replay(["plan", "plan"]) == (200, {"updated": 1})
        assert found("plan") == [cid] and found("plan", "current") == []
        assert found("other", "current") == [cid] and found("unknown") == []
    assert replay(["plan"], trash=True)[0] == 200
    assert found("plan") == [] and found("other", "current") == []
    instance.holders({cid: []})
    assert found("plan") == [cid] and found("other", "current") == []
    instance.stop()


def test_every_request_needs_the_bearer_token(child):
    instance = child()
    assert instance.call("GET", "/v1/status", token=None) == (401, {"error": "unauthorized"})
    assert instance.call("GET", "/v1/status", token="x" * 40) == (401, {"error": "unauthorized"})
    assert instance.call("GET", "/v1/nowhere") == (404, {"error": "not_found"})
    instance.stop()


def test_put_note_indexes_updates_the_epoch_and_refuses_a_wrong_digest(child):
    instance = child()
    cid = content_id("one")
    raw = plain_note("text", "# Pier\n\nThe lantern stands on the pier.\n", topic="Pier lantern")
    status, body = instance.put_note(cid, raw, epoch=1)
    assert status == 200 and body["outcome"] == "indexed" and body["replaced"] is False and body["units"] == 1
    assert body["reader"] == "fallback" and body["reader_refusal"] is None and body["cards"] == 1
    assert instance.put_note(cid, raw, epoch=1)[1]["outcome"] == "unchanged"
    status, body = instance.put_note(cid, raw, epoch=2)
    assert body["outcome"] == "epoch_updated" and body["units"] == 1
    assert instance.call("GET", "/v1/notes")[1] == {"notes": [{"content_id": cid, "note_content_id": note_id(raw), "epoch": 2}], "next": None}
    other = plain_note("text", "# Pier\n\nA different note.\n")
    assert instance.put_note(cid, other, epoch=3)[1]["replaced"] is True
    bad = instance.call("PUT", f"/v1/notes/{cid}", {"note_content_id": content_id("wrong"), "epoch": 1, "markdown": raw.decode()})
    assert bad == (409, {"error": "note_digest_mismatch"})
    for body in ({"epoch": 1}, {"note_content_id": note_id(raw), "epoch": "1", "markdown": raw.decode()},
                 {"note_content_id": note_id(raw), "epoch": 1, "markdown": raw.decode(), "x": 1}):
        assert instance.call("PUT", f"/v1/notes/{cid}", body) == (400, {"error": "malformed"})
    assert instance.call("PUT", f"/v1/notes/{cid}", raw_body=b"{not json")[0] == 400
    assert instance.call("PUT", "/v1/notes/sha256:short", {"note_content_id": note_id(raw), "epoch": 1, "markdown": ""})[0] == 400
    instance.stop()


def test_a_note_over_sixteen_mebibytes_is_too_large(child):
    instance = child()
    raw = ("x" * (16 * 1024 * 1024 + 1)).encode()
    status, body = instance.put_note(content_id("big"), raw)
    assert (status, body) == (413, {"error": "too_large"})
    instance.stop()


def test_listing_notes_pages_by_content_id(child):
    instance = child()
    cids = sorted(content_id(f"n{k}") for k in range(5))
    for k, cid in enumerate(cids):
        instance.put_note(cid, plain_note("text", f"# T\n\nBody {k}.\n"))
    status, page = instance.call("GET", "/v1/notes?limit=2")
    assert [n["content_id"] for n in page["notes"]] == cids[:2] and page["next"] == cids[1]
    status, page = instance.call("GET", f"/v1/notes?limit=10&after={cids[1]}")
    assert [n["content_id"] for n in page["notes"]] == cids[2:] and page["next"] is None
    assert instance.call("GET", "/v1/notes?limit=0")[0] == 400
    instance.stop()


def test_holders_search_and_delete_over_http(child):
    instance = child()
    cid = content_id("holder")
    assert instance.holders({cid: ["file-1"]}) == (200, {"updated": 1})   # the note is not indexed yet
    instance.put_note(cid, plain_note("text", "# Heron\n\nA grey heron stands at the quay.\n"))
    answer = instance.search("grey heron", versions="current")
    assert [n["fileIds"] for n in answer["notes"]] == [["file-1"]]
    assert answer["notes"][0]["note"]["bytes"] > 0 and set(answer) == {"engines", "index", "notes"}
    assert answer["index"]["notes"] == 1
    assert instance.holders({cid: []}) == (200, {"updated": 1})
    assert instance.search("grey heron", versions="current")["notes"] == []
    assert instance.call("PUT", "/v1/holders", {"contents": []})[0] == 400
    assert instance.call("PUT", "/v1/holders", {"contents": [{"content_id": cid, "file_ids": [""]}]})[0] == 400
    assert instance.call("POST", "/v1/search", {"query": ""})[0] == 400
    assert instance.call("DELETE", f"/v1/notes/{cid}")[1] == {"outcome": "removed", "units": 1}
    assert instance.call("DELETE", f"/v1/notes/{cid}")[1] == {"outcome": "absent", "units": 0}
    assert instance.search("grey heron")["notes"] == []
    instance.stop()


def test_the_log_is_in_the_pipelines_form_and_holds_no_query_note_text_or_path(child, tmp_path):
    instance = child()
    cid = content_id("log")
    instance.put_note(cid, plain_note("text", "# Marker\n\nZebrawort is the secret marker word.\n"), epoch=1)
    instance.call("PUT", f"/v1/notes/{cid}", {"note_content_id": content_id("x"), "epoch": 1, "markdown": "a"}, op="a" * 32)
    instance.call("POST", "/v1/search", {"query": "zebrawort secret", "limit": 8, "units_per_note": 3, "versions": "all", "filters": {}},
                  op="c" * 32)
    instance.call("POST", "/v1/search", {"query": ""}, op="b" * 32)
    instance.call("GET", "/v1/status", op="not an id")
    instance.stop()
    text = instance.stderr()
    lines = text.strip().splitlines()
    assert lines and all(LOG_LINE.match(line) for line in lines), [line for line in lines if not LOG_LINE.match(line)]
    assert "zebrawort" not in text.lower() and "secret marker" not in text.lower() and str(tmp_path) not in text
    for event in ("JOBS_CONFIGURED", "SERVICE_READY", "MODEL_NOT_CONFIGURED", "NOTE_INDEXED", "QUERY_ANSWERED"):
        assert event in text, event
    jobs = next(line for line in lines if "JOBS_CONFIGURED" in line)
    assert "offline_flags=given" in jobs and "embed=not_configured" in jobs and "embed_key=-" in jobs
    assert "NETWORK_GUARD" not in text
    assert all("operation_id=" in line for line in lines)
    assert any(("operation_id=" + "c" * 32) in line and "QUERY_ANSWERED" in line for line in lines)
    indexed = next(line for line in lines if "NOTE_INDEXED" in line)
    for field in ("digest=", "epoch=", "note_sha256=", "reader=", "units=", "cards=", "dropped_units=", "moved_cards=", "replaced=", "elapsed_ms="):
        assert field in indexed


def test_the_child_sets_a_missing_offline_flag_and_says_so(tmp_path):
    instance = Child(tmp_path / "s", extra_env={"HF_HUB_OFFLINE": "0"})
    instance.wait_ready()
    instance.stop()
    assert "offline_flags=set_by_child" in instance.stderr()


def test_a_reader_refusal_is_logged_once_and_the_note_still_searchable(child):
    instance = child()
    cid = content_id("pdf")
    raw = plain_note("pdf", "# One\n\nA text about the dredger.\n", sha256="f" * 64)
    status, body = instance.put_note(cid, raw)
    assert body["reader"] == "fallback" and body["reader_refusal"] == "no_facts"
    assert instance.search("dredger")["notes"][0]["contentId"] == cid
    instance.stop()
    assert instance.stderr().count("NOTE_READER_REFUSED") == 1 and "reason=no_facts" in instance.stderr()


def test_the_golden_notes_go_through_the_wire(child):
    instance = child()
    for name in ("text_v4/facts.md", "pdf_facts/facts.md", "speech_v3/facts_all.md"):
        raw = (FIXTURES / name).read_bytes()
        status, body = instance.put_note(content_id(name), raw)
        assert status == 200 and body["reader"] in ("compact", "pdf", "speech") and body["reader_refusal"] is None
    answer = instance.search("lead time seconds", limit=3)
    assert answer["notes"] and answer["notes"][0]["units"][0]["time"]["startMs"] >= 0
    instance.stop()


def test_an_index_cut_at_13_is_emptied_by_14_and_nothing_else_changes(tmp_path):
    """SPEC-106 AC-6: the table's plain cells and the described units' escapes come with `CUT_VERSION` 14: an index of 13 is emptied
    and refilled by cutting and embedding only (the child never touches the graph or the pipeline)."""
    from kos_search.cut import cut_note
    from kos_search.store import CUT_VERSION, Index

    raw = plain_note("docx", "# Part\n\nA quay lantern stands in the yard.")
    opened = Index(tmp_path / "i").open()
    assert opened.action == "created" and CUT_VERSION == 16   # 15 (units bounded in bytes) and 16 (the headings above a unit) empty a 13 as well
    opened.replace_note(content_id("a"), note_id(raw), 1, len(raw), cut_note(raw))
    assert opened.counts(False)["units"] >= 1
    opened.set_meta("cut_version", "13")
    opened.close()
    again = Index(tmp_path / "i").open()
    try:
        assert (again.action, again.reason) == ("emptied", "cut_version")
        assert again.counts(False)["units"] == 0 and again.counts(False)["notes"] == 0
    finally:
        again.close()


def test_vector_retry_is_answered_and_changes_nothing_when_no_job_waits(child):
    instance = child()
    status, body = instance.call("POST", "/v1/vectors/retry", {})
    assert status == 200 and body == {"outcome": "nothing_to_probe"}
    assert instance.stop() == 0
