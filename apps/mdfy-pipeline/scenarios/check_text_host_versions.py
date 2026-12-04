"""Check the watched text route through the real Knowledge OS host using fictional files."""

import argparse
import json
import os
import signal
from pathlib import Path
from time import time
from unittest.mock import patch

from check_host_pipeline import Host, request, sha, sql_rows, until


def write(path, value):
    path.write_bytes(value)
    past = time() - 8
    os.utime(path, (past, past))


def versions(root):
    watch = root / "versions-watch"
    watch.mkdir()
    host = Host(root, "versions")
    original = b"\xef\xbb\xbfFictional catalogue.  \r\n\tSecond line.\rLast"
    normalized = b"Fictional catalogue.  \n\tSecond line.\nLast"
    changed = "Новое вымышленное издание.\r\n".encode()
    extensionless = b"Unrelated file with no suffix"
    first_id, second_id = sha(original), sha(changed)
    with host.run():
        host.ready()
        write(watch / "a.unknown", original)
        write(watch / "b.TXT", original)
        write(watch / "c.md", original)
        write(watch / "plain", extensionless)
        host.watch(watch)

        first = host.result(first_id, success=True)
        assert first["bodySha256"] == sha(normalized)
        # `a.unknown` has no name of a kind: when its submission reached the service first, the item was an unsupported
        # one, and the hinted versions promoted it in a new epoch (SPEC-022). Otherwise the epoch is 0.
        opening = [e["change"] for e in host.feed(first_id)]
        assert first["epoch"] == 0 or opening[:2] == ["received", "step_started"] and "started_again" in opening
        assert host.item(first_id)["kind"] == "text"
        assert host.item(first_id)["source"] == str(host.blobs / first_id)
        assert len(host.wait_version(first_id)) == 3
        # Every version of the bytes ends `ok=true`, or, for the unhinted copy, `ok=false unsupported_source`.
        until(lambda: len([e for e in host.events() if e.get("result", {}).get("digest") == first_id]) >= 3,
              "an outcome of each version of the first bytes")
        for event in host.events():
            result = event.get("result")
            if result and result.get("digest") == first_id:
                assert result["ok"] or result["reason"] == "unsupported_source", result
        assert host.result(sha(extensionless), success=False)["reason"] == "unsupported_source"
        assert host.item(sha(extensionless))["kind"] == "unknown"
        assert host.content(first_id) == original and host.item(first_id)["note"]["markdown"] == first["markdown"]
        assert [e["change"] for e in host.feed(first_id)].count("received") == 1

        write(watch / "b.TXT", changed)
        second = host.result(second_id, success=True)
        assert second["itemId"] != first["itemId"]
        assert second["bodySha256"] == sha(changed.replace(b"\r\n", b"\n"))
        assert host.content(second_id) == changed and host.content(first_id) == original
        # Neither raw fixture occurs in the instance, even though both normalized notes live in SQLite.
        local_files = [entry for entry in host.instance.iterdir() if entry.is_file()]
        assert all(original not in entry.read_bytes() and changed not in entry.read_bytes() for entry in local_files)
        restarted = until(host.issue("again", first_id), "old host version restart")
        assert restarted["ok"] and restarted["epoch"] > first["epoch"]
        assert restarted["bodySha256"] == first["bodySha256"] and restarted["itemId"] == first["itemId"]
        assert restarted["describe"]["reason"] == "model_not_configured" and "pages" not in restarted["convert"]
        assert host.item(second_id)["epoch"] == 0
    return {"original_items": 2, "older_version_restarts": 1, "unsupported_placements_as_items": 1}


def intake(root):
    watch = root / "intake-watch"
    watch.mkdir()
    staging = root / "intake-staging"
    staging.mkdir()
    host = Host(root, "intake", controlled=True)

    def submit(path):
        return json.loads(request(host.pipeline_port, "POST", "/v1/notes", {"path": str(path), "wait_seconds": 2},
                                  token=host.owned["token"]))

    with host.run():
        host.ready()
        host.watch(watch)
        prior = staging / "legacy"
        prior_bytes = b"A fictional note with preserved text.\n"
        prior_digest = sha(prior_bytes)
        write(prior, prior_bytes)
        old = submit(prior)
        assert old["final"] and old["kind"] == "unknown" and old["epoch"] == 0
        old_feed = host.feed(prior_digest)

        host.hold("pre_take")
        old_boundaries = host.boundaries("pre_take")
        write(watch / "promote.TXT", prior_bytes)
        until(lambda: host.boundaries("pre_take") > old_boundaries, "promotion queued")
        queued = host.item(prior_digest)
        assert not queued["final"] and queued["kind"] == "unknown"
        host.release("pre_take")
        promoted = host.result(prior_digest, success=True)
        assert promoted["itemId"] == old["item_id"] and promoted["epoch"] > 0
        assert promoted["bodySha256"] == prior_digest
        new_feed = host.feed(prior_digest)
        assert new_feed[:len(old_feed)] == old_feed and [e["change"] for e in new_feed].count("started_again") == 1
        assert submit(prior)["epoch"] == promoted["epoch"]

        for boundary in ("host", "worker"):
            payload = f"Fictional candidate for {boundary} digest test.".encode()
            digest = sha(payload)
            key = digest if boundary == "host" else "pre_take"
            host.hold(key)
            old_boundaries = host.boundaries("pre_take")
            write(watch / f"{boundary}.md", payload)
            if boundary == "worker":
                until(lambda: host.boundaries("pre_take") > old_boundaries, "held before typed take-in")
                assert host.item(digest)["kind"] is None
            else:
                until(lambda: any(e.get("label") == "before-submit" and e.get("digest") == digest
                                  for e in host.events()), "held before host submit")
            replacement = b"Fictional changed version at boundary."
            alternate = staging / "replacement"
            write(alternate, replacement)
            alternate.replace(host.blobs / digest)
            host.release(key)
            assert host.result(digest, success=False)["reason"] == "changed_since_submitted"
            # The host uses a provisional receipt (SPEC-022). In both cases the worker detects
            # the change after admission and exposes the refusal under the expected digest.
            assert host.trace("SUBMISSION_ACKNOWLEDGED", digest)["outcome"] == "queued"
            assert host.item(digest, expected=409)["errors"][0]["code"] == "changed_since_submitted"
            replacement_digest = sha(replacement)
            assert host.item(replacement_digest, expected=404)["errors"][0]["code"] == "item_not_found"
            assert not sql_rows(host.instance / "door.sqlite3", "SELECT item_id FROM items WHERE sha256 IN (?, ?)",
                                (digest, replacement_digest))
    return {"promotions": 1, "digest_refusals": 2, "replacement_receipts": 0}


def recovery(root):
    watch = root / "recovery-watch"
    watch.mkdir()
    placements = {
        "typed.md": b"Fictional Markdown recovery after process loss.",
        "typed.txt": b"Fictional text recovery after process loss.",
    }
    with Host(root, "recovery", controlled=True).run() as host:
        child = host.ready()
        host.watch(watch)
        host.hold("pre_take")
        for name, body in placements.items():
            write(watch / name, body)
        for body in placements.values():
            digest = sha(body)
            acknowledgement = host.trace("SUBMISSION_ACKNOWLEDGED", digest)
            assert acknowledgement["outcome"] == "queued"
            host.trace("OBSERVATION_STARTED", digest)
            assert host.item(digest)["item_id"] is None
        assert host.feed() == []
        database = host.instance / "door.sqlite3"
        assert not sql_rows(database, "SELECT item_id FROM items")
        os.kill(child["pid"], signal.SIGKILL)
        assert host.trace("CHILD_EXIT")["signal"] == "SIGKILL"
        for body in placements.values():
            assert host.trace("OBSERVATION_SUSPENDED", sha(body))["reason"] == "child_exited"
        assert not any(event.get("result") for event in host.events())

        host.ready(after=child["pid"])
        reconciled = until(lambda: next((row for row in host.traces()
                                        if row["block"] == "RECONCILED" and row["versions"] == len(placements)), None),
                           "automatic reconciliation after the worker restart")
        assert reconciled["submitted"] == len(placements) and reconciled["lookup_failed"] == 0
        host.release("pre_take")
        for body in placements.values():
            digest = sha(body)
            result = host.result(digest, success=True)
            item = host.item(digest)
            assert item["final"] and item["kind"] == "text" and item["epoch"] == 0
            assert result["epoch"] == 0 and result["bodySha256"] == digest
            assert host.content(digest) == body and len(host.versions(digest)) == 1
            changes = [event["change"] for event in host.feed(digest)]
            assert changes.count("received") == 1 and "started_again" not in changes
            [stored] = sql_rows(database, "SELECT item_id, epoch, kind, note FROM items WHERE sha256 = ?", (digest,))
            assert (stored["item_id"], stored["epoch"], stored["kind"]) == (item["item_id"], 0, "text")
            assert result["markdown"] == item["note"]["markdown"] and json.loads(stored["note"]) == item["note"]

        # SPEC-007 still requires explicit digest-only recovery to use no text hint for an unreceipted blob.
        unhinted = b"Fictional digest-only recovery without a watched placement."
        unhinted_digest = sha(unhinted)
        (host.blobs / unhinted_digest).write_bytes(unhinted)
        assert host.item(unhinted_digest, expected=404)["errors"][0]["code"] == "item_not_found"
        result = until(host.issue("recover", unhinted_digest), "digest-only recovery result")
        assert not result["ok"] and result["reason"] == "unsupported_source"
        item = host.item(unhinted_digest)
        assert item["final"] and item["kind"] == "unknown" and item["epoch"] == 0 and item["note"] is None
        changes = [event["change"] for event in host.feed(unhinted_digest)]
        assert changes.count("received") == 1 and "started_again" not in changes
    return {"typed_recoveries": len(placements), "digest_only_text_receipts": 0}


def legacy(root):
    """AC-10 of SPEC-023: texts in older encodings through the watched folder, with a change of setting in between."""
    from itertools import repeat
    from check_host_pipeline import MODEL_VARIABLES
    from compact_note_reader import read_note
    from check_pdf_recovery import model_env, provider
    from check_text_acceptance import fragment_response, rows, single_synthesis
    import text_encoding_fixtures as texts

    fixtures = {item.name: item for item in texts.small()}
    names = {"ru": "ru-1251.txt", "de": "de-1252.md", "en": "en-a9.txt", "u16": "utf16le.txt", "koi": "ru-koi8r.txt"}
    watch = root / "legacy-watch"
    watch.mkdir()
    digests = {key: sha(fixtures[name].data) for key, name in names.items()}
    held = digests["ru"]

    def answer(request):
        schema = request["response_format"]["json_schema"]["schema"]["properties"]
        if "meeting_record" in schema:  # the type request (SPEC-071)
            return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": "report"}
        if "concepts" in schema and "overview" in schema:
            return {"chapters": [], "overview": [], "outcomes": [], "concepts": []}
        if "fragments" not in schema:
            return single_synthesis(request)
        body = "".join(row["text"] for row in rows(request))
        words = [line.split(" ") for line in body.split("\n")]
        quote = next(q for line in words for i in range(len(line) - 2) for q in [" ".join(line[i:i + 3])]
                     if body.count(q) == 1)
        return fragment_response(quote, summary="A fictional note.")

    def describe_started_in(database, digest):
        rows = sql_rows(database, "SELECT e.change AS change, e.fields AS fields FROM events e JOIN items i "
                                  "ON i.item_id = e.item_id WHERE i.sha256 = ?", (digest,))
        return any(r["change"] == "step_started" and json.loads(r["fields"]).get("step") == "describe" for r in rows)

    saved_allow = Host.allow
    Host.allow = (*MODEL_VARIABLES, "MEMORY_OS_FAULT", "MEMORY_OS_LEGACY_TEXT_ENCODING")
    try:
        with provider(repeat(answer)) as (port, requests):
            env = model_env(port, ("text",))
            first = Host(root, "legacy-first")
            with patch.dict(os.environ, {**env, "MEMORY_OS_FAULT": f"exit:{held}:describe"}, clear=True), first.run():
                first.ready()
                first.watch(watch)
                for key in ("de", "en", "u16", "koi"):
                    write(watch / names[key], fixtures[names[key]].data)
                for key in ("de", "en", "u16"):
                    first.result(digests[key], success=True)
                refused = first.result(digests["koi"], success=False)
                assert refused["reason"] == "invalid_text_encoding", refused
                for key in ("de", "en", "u16"):
                    item = until(lambda key=key: next(iter(
                        [i for i in [first.item(digests[key])] if i["stages"]["describe"]["state"] in ("done", "failed")]
                    ), None), "described item", 90)
                    assert item["stages"]["describe"]["state"] == "done", (key, item["stages"]["describe"])
                    header = item["note"]["header"]
                    assert header["converter"] == "utf8" and header["section_map_version"] == 6
                    assert (header["source_encoding"], header["source_encoding_basis"]) == (
                        fixtures[names[key]].encoding, fixtures[names[key]].basis)
                    assert item["note"]["header"]["sha256"] == digests[key]
                    assert read_note(item["note"]["markdown"])["source"] == fixtures[names[key]].twin.replace(b"\r\n", b"\n")
                koi = first.item(digests["koi"])
                assert koi["note"] is None and koi["stages"]["convert"]["reason"] == "invalid_text_encoding"
                before = requests.qsize()
                database = first.instance / "door.sqlite3"
                def descriptions():
                    return len(sql_rows(database, "SELECT unit FROM attempts WHERE step = 'describe'"))
                started = descriptions()
                write(watch / names["ru"], fixtures[names["ru"]].data)
                # The service ends right after that unit's start is recorded; stop the host before the restarted
                # service can start the unit again (the unit has three attempts).
                until(lambda: descriptions() > started, "the held description's start was recorded", 60)
                first.stop()
                assert describe_started_in(database, held)
                first_traces = first.traces()
            second = Host(root, "legacy-second", persisted=first.root)
            none = {**env, "MEMORY_OS_LEGACY_TEXT_ENCODING": "none"}
            with patch.dict(os.environ, none, clear=True), second.run():
                second.ready()
                item = until(lambda: next(iter(
                    [i for i in [second.item(held)] if i["stages"]["describe"]["state"] in ("done", "failed")]
                ), None), "the recovered description", 90)
                describe = item["stages"]["describe"]
                assert describe["state"] == "failed" and describe["reason"] == "invalid_text_encoding", describe
                base = item["note"]
                assert base is not None and base["header"]["source_encoding"] == "windows-1251"
                assert "section_map_version" not in base["header"]  # the base note is kept
                assert requests.qsize() == before, "the recovered description sent a model request"
                replacement = "Заменённая версия: теперь файл в UTF-8.\n".encode()
                write(watch / names["de"], replacement)
                new = second.result(sha(replacement), success=True)
                assert new["itemId"] != second.item(digests["de"])["item_id"]
                second_traces = second.traces()
    finally:
        Host.allow = saved_allow
    traces = first_traces + second_traces
    assert not any(row["block"] == "RELAY_DROPPED" for row in traces), "a trace line was dropped"
    normalized = {row["sha256"]: row for row in traces if row["block"] == "TEXT_NORMALIZED"}
    for key in ("ru", "de", "en", "u16"):
        assert {"encoding", "basis"} <= set(normalized[digests[key]])
    assert normalized[digests["de"]]["encoding"] == "windows-1252" and normalized[digests["de"]]["basis"] == "letters"
    assert normalized[sha(replacement)]["encoding"] == "utf-8"
    weighed = {row["sha256"] for row in traces if row["block"] == "ENCODING_WEIGHED"}
    assert weighed == {digests["ru"], digests["de"], digests["koi"]}, weighed
    assert any(row["block"] == "READER_RETURNED" and row.get("reason") == "invalid_text_encoding" for row in second_traces)
    assert any(row["block"] == "FAULT_ARMED" for row in first_traces)
    return {"readable": 4, "refused": 1, "recovered_description_requests": 0, "dropped_lines": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path, help="new local workspace outside version control")
    parser.add_argument("--only", choices=("versions", "intake", "recovery", "legacy"))
    args = parser.parse_args()
    os.umask(0o077)
    workspace = args.workspace.resolve()
    if any((ancestor / ".git").exists() for ancestor in workspace.parents):
        parser.error("place the workspace outside version control")
    workspace.mkdir(mode=0o700)
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith("MEMORY_OS_") and key != "OPENAI_API_KEY"}
    with patch.dict(os.environ, environment, clear=True):
        for check in (versions, intake, recovery, legacy):
            if args.only is None or args.only == check.__name__:
                print(json.dumps({check.__name__: check(workspace)}, sort_keys=True))


if __name__ == "__main__":
    main()
