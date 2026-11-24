"""SPEC-011 AC-8 (T-013): a describe-only reprocess loses nothing and the host returns its result.

Runs the real host (`pnpm start`) over disposable copies of ONE saved host folder that holds the invented
61-minute meeting converted and described by the real model (made by `check_watched_speech.py ROOT SOURCE voice`).
Each case copies that folder, starts a host over the copy with its own configuration, posts
`POST /v1/notes/{sha256}/again` to the module service through the host's own port and token (the host's
reprocess request is not changed and has no `step`), reads the item, the event feed, the service's SQLite and the
host's log, and prints verdicts and counts only. Nothing private is read.

    python scenarios/check_t013_describe.py NEW_ROOT SAVED_HOST_FOLDER SOURCE.wav CASE [CASE ...]

Cases: refusals (role off, text item, failed conversion; unlisted digest; usage), mismatch (base digest does
not match), failure (controlled provider 503 after the epoch opens, then re-placement and restart), success
(real model, then re-placement and restart; also epoch_not_final and what a caller sees while the epoch runs).
The success case needs OPENAI_API_KEY in THIS process (the host passes it to the service only).
"""
import argparse
from contextlib import closing
from hashlib import file_digest, sha256
import http.client
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from time import monotonic, sleep

from check_host_pipeline import MODEL_VARIABLES, Host, sql_rows
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from check_watched_speech import await_result, place_source
import speech_note_reader as reader

HERE = Path(__file__).resolve().parent
KEEP = ("MEMORY_OS_WHISPER_MODEL", "MEMORY_OS_WHISPER_GPU")
WATCH = ("SPEECH_RECOGNITION", "SPEECH_CORE_READY", "SPEECH_CHECKPOINT", "MEDIA_STREAM_SELECTED", "MEDIA_DECODE")
SHOWN = ("again", "SPEECH_BASE_REUSED", "SPEECH_DESCRIPTION_AUTHORIZED", "SPEECH_DESCRIPTION_SKIPPED",
         "SPEECH_REFERENCES_SELECTED", "SPEECH_GUIDE_VALIDATED", "MEDIA_BOUNDARY_FAILED", "RESULT_COMMITTED",
         "RESULT_ACCEPTED", "RESULT_VERIFIED", "QUEUED", "JOINED", "REFUSED", "DROPPED", "FAILED",
         "SPEECH_CORE_READY", "SPEECH_RECOGNITION_COMPLETED")
FAIL = []


def verdict(name, ok, **fields):
    if not ok:
        FAIL.append(name)
    print(json.dumps({"check": name, "verdict": "pass" if ok else "FAIL", **fields}, ensure_ascii=False, default=str),
          flush=True)
    return ok


def clean_environment():
    for name in [n for n in os.environ if n.startswith("MEMORY_OS_") and n not in KEEP]:
        os.environ.pop(name)
    os.environ.pop("PYTHONPATH", None)


def configure(mode, digest, base_url=None, audit=None):
    """off | closed (role on, nothing listens) | closed-other (digest not listed) | controlled | real."""
    key = os.environ.get("OPENAI_API_KEY") if mode == "real" else None
    clean_environment()
    os.environ.pop("OPENAI_API_KEY", None)
    if mode == "off":
        return
    endpoint = {"closed": "http://127.0.0.1:9/v1", "closed-other": "http://127.0.0.1:9/v1",
                "controlled": base_url, "real": "https://api.openai.com/v1"}[mode]
    model = "controlled-text" if mode == "controlled" else "gpt-6.1-terra"
    for name in ("MEMORY_OS_TEXT_MODEL", "MEMORY_OS_SPEECH_TEXT_MODEL"):
        os.environ[name] = model
    for name in ("MEMORY_OS_TEXT_ENDPOINT", "MEMORY_OS_SPEECH_TEXT_ENDPOINT"):
        os.environ[name] = endpoint
    other = sha256(b"another invented recording").hexdigest()
    os.environ["MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256"] = other if mode == "closed-other" else digest
    if mode == "real":
        os.environ.update(MEMORY_OS_ALLOWED_SHA256=digest, MEMORY_OS_ALLOWED_MODEL="gpt-6.1-terra",
                          MEMORY_OS_RESTRICT_MODEL_ACCESS="1")
        os.environ["OPENAI_API_KEY"] = key or ""
        if audit is not None:
            audit.mkdir(exist_ok=True)
            (audit / "sitecustomize.py").write_text(
                "import os\nif os.environ.get('DATA_DIR'):\n from speech_egress_audit import install\n install()\n")
            os.environ["SPEECH_ACCEPTANCE_AUDIT"] = str(audit / "provider-counts.json")
            os.environ["PYTHONPATH"] = os.pathsep.join((str(audit), str(HERE)))


def copy_store(saved, root, name, digest, mismatch=False):
    store = root / name / "store"
    (root / name).mkdir(mode=0o700, exist_ok=True)
    subprocess.run(["/bin/cp", "-c", "-R", str(saved), str(store)], check=True)
    database = store / "data" / "mdfy-pipeline" / "door.sqlite3"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("UPDATE items SET source = ? WHERE sha256 = ?", (str(store / "blobs" / digest), digest))
        if mismatch:
            row = db.execute("SELECT provenance FROM items WHERE sha256 = ?", (digest,)).fetchone()
            provenance = json.loads(row[0])
            old = provenance["note_sha256"]
            provenance["note_sha256"] = ("0" if old[0] != "0" else "1") + old[1:]
            db.execute("UPDATE items SET provenance = ? WHERE sha256 = ?", (json.dumps(provenance), digest))
    return store


def post(host, digest, body, wait=None):
    payload = dict(body)
    with closing(http.client.HTTPConnection("127.0.0.1", host.pipeline_port, timeout=60)) as connection:
        connection.request("POST", f"/v1/notes/{digest}/again", json.dumps(payload),
                           {"Authorization": f"Bearer {host.owned['token']}", "Content-Type": "application/json"})
        response = connection.getresponse()
        data = response.read()
    return response.status, (json.loads(data) if data else None)


def state(host, digest):
    """Independently read state: the service's SQLite (read-only) and the item as a caller sees it."""
    rows = sql_rows(host.instance / "door.sqlite3",
                    "SELECT epoch, convert, describe, describe_reason, describe_model, provenance, note FROM items WHERE sha256=?",
                    (digest,))
    row = rows[0] if rows else {}
    note = json.loads(row["note"]) if row.get("note") else None
    events = sql_rows(host.instance / "door.sqlite3",
                      "SELECT count(*) AS n, max(seq) AS last FROM events WHERE item_id=(SELECT item_id FROM items WHERE sha256=?)",
                      (digest,))
    return {"epoch": row.get("epoch"), "convert": row.get("convert"), "describe": row.get("describe"),
            "describe_reason": row.get("describe_reason"), "describe_model": row.get("describe_model"),
            "provenance": json.loads(row["provenance"]) if row.get("provenance") else None,
            "note_sha256": note["sha256"] if note else None, "note": note["markdown"] if note else None,
            "events": events[0]["n"], "last_event": events[0]["last"]}


def stage_view(item):
    return {"epoch": item["epoch"], "final": item["final"],
            "stages": {k: [v["state"], v.get("reason")] for k, v in item["stages"].items()},
            "note_sha256": (item.get("note") or {}).get("sha256")}


def host_rows(host, since=0):
    rows = host.traces()
    return rows[since:]


def brief(rows):
    return [{k: v for k, v in r.items() if k not in ("timestamp", "source", "child_timestamp", "operation", "unit")}
            for r in rows if r.get("block") in SHOWN]


def recognition_rows(rows):
    return [r for r in rows if any(r.get("block", "").startswith(w) for w in WATCH)]


def wait_final(host, digest, epoch_above, views, seconds=30 * 60, midway=None):
    started = monotonic()
    done_midway = False
    while monotonic() - started < seconds:
        item = host.item(digest)
        view = stage_view(item)
        if not views or views[-1] != view:
            views.append(view)
        if midway and not done_midway and item["epoch"] > epoch_above and not item["final"]:
            done_midway = True
            midway(item)
        if item["epoch"] > epoch_above and item["final"]:
            return item
        sleep(0.4)
    raise RuntimeError("describe-only epoch did not become final")


def result_of(host, digest, count):
    started = monotonic()
    while monotonic() - started < 10 * 60:
        results = [e["result"] for e in host.events() if e.get("result", {}).get("digest") == digest]
        if len(results) > count:
            return results[count]
        sleep(0.3)
    raise RuntimeError("no host result")


def place_again(host, source, root, digest, label):
    inbox = root / f"inbox-{label}"
    inbox.mkdir(exist_ok=True)
    count = len([e for e in host.events() if e.get("result", {}).get("digest") == digest])
    host.watch(inbox)
    place_source(source, inbox / ("placement" + source.suffix))
    return result_of(host, digest, count)


def text_item_and_failed_item(root, host, digest_of):
    """Place an invented text file and an invented undecodable recording; wait for their final results."""
    inbox = root / "inbox-others"
    inbox.mkdir()
    host.watch(inbox)
    text = b"An invented memo about a harbor survey. The south pier opens at nine.\n" * 4
    junk = b"RIFF" + (b"\x00\x13\x37\x42" * 2048)  # not a decodable recording
    out = {}
    for label, name, data in (("text", "memo.txt", text), ("failed", "broken.wav", junk)):
        staged = root / name
        staged.write_bytes(data)
        digest = sha256(data).hexdigest()
        place_source(staged, inbox / name)
        out[label] = (digest, await_result_any(host, digest))
    return out


def await_result_any(host, digest):
    started = monotonic()
    while monotonic() - started < 300:
        for e in host.events():
            if e.get("result", {}).get("digest") == digest:
                return e["result"]
        sleep(0.3)
    return None


def refusals(root, saved, source, digest):
    saved_state = None
    plan = [
        ("role-off", "off", [({"step": "describe"}, 409, "model_not_configured")]),
        ("unlisted", "closed-other", [({"step": "describe"}, 409, "speech_text_not_authorized")]),
        ("usage", "closed", [({"step": "other"}, 400, "usage"), ({"step": "describe", "extra": 1}, 400, "usage"),
                             ({"step": 7}, 400, "usage")]),
    ]
    for name, mode, bodies in plan:
        store = copy_store(saved, root, f"ref-{name}", digest)
        configure(mode, digest)
        host = Host(root / f"ref-{name}", "host", persisted=store)
        with host.run():
            host.ready()
            before = state(host, digest)
            feed_before = len(host.feed(digest))
            cases = list(bodies)
            others = None
            if name == "role-off":
                others = text_item_and_failed_item(root / f"ref-{name}", host, digest)
                for label, (other_digest, result) in others.items():
                    item = host.item(other_digest)
                    expected = (422, "step_not_supported") if label == "text" else (409, "base_unavailable")
                    status, reply = post(host, other_digest, {"step": "describe"})
                    verdict(f"refusal:{label}-item", (status, (reply or {}).get("error", {}).get("reason")
                            if isinstance(reply.get("error"), dict) else reply.get("reason")) == expected or
                            (status, json.dumps(reply)) and status == expected[0] and expected[1] in json.dumps(reply),
                            status=status, expected=list(expected), reply=reply, kind=item["kind"], final=item["final"],
                            stages={k: [v["state"], v.get("reason")] for k, v in item["stages"].items()},
                            epoch_before=item["epoch"], epoch_after=host.item(other_digest)["epoch"])
            for body, want_status, want_reason in cases:
                status, reply = post(host, digest, body)
                after = state(host, digest)
                text = json.dumps(reply)
                verdict(f"refusal:{name}:{json.dumps(body)}", status == want_status and want_reason in text,
                        status=status, expected=[want_status, want_reason], reply=reply,
                        epoch_unchanged=after["epoch"] == before["epoch"], note_unchanged=after["note"] == before["note"],
                        events_unchanged=after["events"] == before["events"] and len(host.feed(digest)) == feed_before)
            rows = host.traces()
            (root / f"ref-{name}" / "host-log-refusals.json").write_text(json.dumps(brief(rows), indent=1))
            again = [r for r in rows if r.get("function") == "again"]
            verdict(f"refusal:{name}:log", not any(r["block"] in ("QUEUED", "JOINED") for r in again),
                    again_lines=[{k: r.get(k) for k in ("block", "step", "reason") if k in r} for r in again],
                    recognition_rows=len(recognition_rows(rows)))
            saved_state = state(host, digest)
    return saved_state


def describe_case(root, saved, source, digest, name, mode, *, mismatch=False, expect, midway=False, provider=None):
    folder = root / name
    store = copy_store(saved, root, name, digest, mismatch=mismatch)
    base_url = None
    process = None
    if mode == "controlled":
        process = subprocess.Popen([sys.executable, "-B", str(HERE / "speech_controlled_provider.py"), "--mode",
                                    "unavailable", "--counts", str(folder / "provider-counts.jsonl")],
                                   stdout=subprocess.PIPE, text=True, cwd=str(HERE))
        base_url = json.loads(process.stdout.readline())["base_url"]
    configure(mode, digest, base_url, audit=folder / "audit")
    views, extra = [], {}
    try:
        host = Host(folder, "host", persisted=store)
        with host.run():
            host.ready()
            before = state(host, digest)
            item_before = host.item(digest)
            earlier = before["note"].encode()
            earlier_header = reader.read_speech_note(earlier)
            feed_before = host.feed(digest)
            marker = len(host.traces())
            status, reply = post(host, digest, {"step": "describe", "wait_seconds": 0})
            verdict(f"{name}:request", status == 200 and (reply.get("again") or {}).get("step") == "describe", status=status,
                    again=(reply or {}).get("again"), reply_epoch=(reply or {}).get("epoch"), final=(reply or {}).get("final"))
            seen = {}

            def during(item):
                seen["view"] = stage_view(item)
                seen["note_equal_earlier"] = (item.get("note") or {}).get("markdown", "").encode() == earlier
                if midway:
                    status2, reply2 = post(host, digest, {"step": "describe"})
                    after = state(host, digest)
                    seen["not_final_refusal"] = [status2, reply2]
                    seen["not_final_state_ok"] = after["epoch"] == item["epoch"] and after["events"] >= before["events"]

            final = wait_final(host, digest, before["epoch"], views, midway=during)
            after = state(host, digest)
            feed = host.feed(digest)
            new_events = [e for e in feed if e["seq"] > feed_before[-1]["seq"]]
            rows = host.traces()[marker:]
            (folder / "views.json").write_text(json.dumps(views, indent=1))
            (folder / "feed-new.json").write_text(json.dumps(new_events, indent=1))
            (folder / "host-log-describe.json").write_text(json.dumps(brief(rows), indent=1))
            (folder / "host-log-describe-full.json").write_text(json.dumps(rows, indent=1))
            opening = [(e["change"], e.get("step"), e.get("outcome"), e.get("route"),
                        e.get("note_sha256", None) and (e["note_sha256"] == before["note_sha256"])) for e in new_events[:5]]
            describe_events = [(e["change"], e.get("step"), e.get("outcome"), e.get("reason")) for e in new_events[5:]]
            verdict(f"{name}:opening_events",
                    [o[0] for o in opening] == ["started_again", "step_started", "converted", "note_written", "step_finished"]
                    and opening[0][1] == "describe" and opening[1][1] == "convert" and opening[3][4] is True
                    and opening[4][2] == "done" and opening[4][3] == "reused",
                    opening=opening, then=describe_events,
                    recognition_events_in_feed=[e["change"] for e in new_events
                                                if any(w in e["change"] for w in ("recogn", "decode", "checkpoint", "segment"))],
                    recognition_rows_in_host_log=len(recognition_rows(rows)),
                    started_again_epoch=new_events[0]["seq"], new_epoch=final["epoch"])
            verdict(f"{name}:while_epoch_runs", seen.get("view") is not None and seen["view"]["final"] is False
                    and seen["view"]["stages"]["convert"][0] == "done" and seen["view"]["stages"]["describe"][0] == "waiting"
                    and seen["note_equal_earlier"], observed=seen.get("view"), note_equal_earlier=seen.get("note_equal_earlier"),
                    distinct_views=views)
            if midway:
                verdict(f"{name}:epoch_not_final", seen.get("not_final_refusal", [None])[0] == 409
                        and "epoch_not_final" in json.dumps(seen.get("not_final_refusal")) and seen.get("not_final_state_ok"),
                        reply=seen.get("not_final_refusal"))
            new_note = after["note"].encode()
            log_blocks = brief(rows)
            tail = {"describe": [after["describe"], after["describe_reason"]], "describe_model": after["describe_model"],
                    "note_sha256_before": before["note_sha256"], "note_sha256_after": after["note_sha256"]}
            want_state, want_reason = expect
            verdict(f"{name}:outcome", [after["describe"], after["describe_reason"]] == [want_state, want_reason], **tail)
            if want_state == "done":
                parsed = reader.read_speech_note(new_note)
                verdict(f"{name}:new_v2_note", parsed["guide_version"] == 2 and new_note != earlier
                        and parsed["header"]["transcript_sha256"] == earlier_header["header"]["transcript_sha256"]
                        and parsed["header"]["timeline_sha256"] == earlier_header["header"]["timeline_sha256"]
                        and final["note"]["sha256"] == after["note_sha256"],
                        guide_version=parsed["guide_version"], rows=len(parsed["rows"]), bytes=len(new_note),
                        earlier_bytes=len(earlier), earlier_guide_version=earlier_header["guide_version"],
                        provenance_before=before["provenance"], provenance_after=after["provenance"])
            else:
                verdict(f"{name}:earlier_note_kept_byte_for_byte", new_note == earlier and final["note"]["sha256"] == before["note_sha256"],
                        bytes=len(new_note), earlier_enriched=earlier_header["guide_version"] is not None,
                        enriched_by_equals_stage_model=after["describe_model"] == earlier_header["header"].get("enriched_by"))
            reused = [r for r in rows if r.get("block") == "SPEECH_BASE_REUSED"]
            again = [r for r in rows if r.get("function") == "again"]
            verdict(f"{name}:host_log_keys", len(reused) == 1 and all(k in reused[0] for k in ("from_epoch", "note_sha256", "base_note_sha256"))
                    and reused[0]["note_sha256"] == before["note_sha256"]
                    and reused[0]["base_note_sha256"] == before["provenance"]["note_sha256"]
                    and any(r.get("step") == "describe" for r in again) and not any(r.get("block") == "SPEECH_CORE_READY" for r in rows),
                    again=[{k: r.get(k) for k in ("block", "step", "reason") if k in r} for r in again],
                    base_reused=[{k: v for k, v in r.items() if k in ("from_epoch", "epoch", "note_sha256", "base_note_sha256", "unit")}
                                 for r in reused])
            first = place_again(host, source, folder, digest, "first")
            checks = {"host_ok": first.get("ok"), "reason": first.get("reason"), "epoch": first.get("epoch"),
                      "describe": first.get("describe"), "note_equal": first.get("markdown", "").encode() == new_note}
            verdict(f"{name}:replacement_returns_current_note", first.get("ok") is True and checks["note_equal"]
                    and first.get("epoch") == final["epoch"], **checks)
            accepted = [r for r in host.traces() if r.get("block") in ("RESULT_ACCEPTED", "RESULT_VERIFIED")]
            (folder / "host-log-accepted.json").write_text(json.dumps(accepted, indent=1))
            verdict(f"{name}:host_acceptance_logged", any(r.get("epoch") == final["epoch"]
                    and r.get("markdownSha256") == after["note_sha256"] for r in accepted),
                    acceptance=[{k: r.get(k) for k in ("block", "epoch", "baseline", "markdownSha256", "describeState",
                                                       "describeReason", "describeModel", "itemId") if k in r} for r in accepted])
        # restart over the same store
        configure(mode, digest, base_url, audit=folder / "audit")
        again_host = Host(folder, "restart", persisted=store)
        with again_host.run():
            again_host.ready()
            item = again_host.item(digest)
            returned = item["note"]["markdown"].encode()
            second = place_again(again_host, source, folder, digest, "second")
            still = again_host.item(digest)["note"]["markdown"].encode()
            accepted2 = [r for r in again_host.traces() if r.get("block") in ("RESULT_ACCEPTED", "RESULT_VERIFIED")]
            verdict(f"{name}:survives_restart_and_replacement",
                    returned == new_note and still == new_note and second.get("ok") is True
                    and second.get("markdown", "").encode() == new_note and state(again_host, digest)["note"].encode() == new_note,
                    item_after_restart_equal=returned == new_note, item_after_replacement_equal=still == new_note,
                    host_ok=second.get("ok"), host_reason=second.get("reason"), describe=second.get("describe"),
                    epoch=item["epoch"], stages=stage_view(item)["stages"],
                    acceptance=[{k: r.get(k) for k in ("block", "epoch", "markdownSha256", "describeState", "describeReason") if k in r}
                                for r in accepted2])
    finally:
        if process:
            calls = []
            counts = folder / "provider-counts.jsonl"
            if counts.exists():
                calls = [json.loads(l) for l in counts.read_text().splitlines()]
            process.terminate()
            process.wait(timeout=10)
            print(json.dumps({"check": f"{name}:provider_calls", "calls": len(calls)}), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path)
    parser.add_argument("saved", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("cases", nargs="+", choices=("refusals", "mismatch", "failure", "success"))
    args = parser.parse_args(argv)
    os.umask(0o077)
    root, saved, source = args.root.resolve(), args.saved.resolve(strict=True), args.source.resolve(strict=True)
    root.mkdir(mode=0o700, exist_ok=True)
    with source.open("rb") as f:
        digest = file_digest(f, "sha256").hexdigest()
    for case in args.cases:
        if case == "refusals":
            refusals(root, saved, source, digest)
        elif case == "mismatch":
            describe_case(root, saved, source, digest, "mismatch", "controlled", mismatch=True,
                          expect=("failed", "media_timeline_invalid"))
        elif case == "failure":
            describe_case(root, saved, source, digest, "failure", "controlled", expect=("failed", "model_refused"))
        elif case == "success":
            describe_case(root, saved, source, digest, "success", "real", expect=("done", "described"), midway=True)
    print(json.dumps({"failed_checks": FAIL}))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
