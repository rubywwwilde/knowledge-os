"""Exercise the real host watcher and preserve native notes plus interruption evidence."""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import signal
import shutil
import sys
import subprocess
from time import monotonic, sleep

from check_host_pipeline import MODEL_VARIABLES, Host, sql_rows
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose


def await_result(host, digest, get=None):
    started = monotonic()
    while monotonic() - started < 55 * 60:
        if get:
            result = get()
        else:
            result = next((e["result"] for e in host.events() if e.get("result",{}).get("digest") == digest), None)
        if result:
            return result
        sleep(0.3)
    raise RuntimeError("host observation timed out")


def export(host, source, digest, root, label, result):
    item = host.item(digest)
    states = {k: [v["state"], v.get("reason")] for k,v in item["stages"].items()}
    events = host.feed(digest)
    (root/(label+"-events.json")).write_text(json.dumps(events,indent=2))
    summary = dict(stages=states, host_ok=result.get("ok"), host_reason=result.get("reason"))
    print(label, summary, flush=True)
    (root/(label+"-summary.json")).write_text(json.dumps(summary,indent=2))
    note = item.get("note")
    if note:
        raw = note["markdown"].encode()
        assert sha256(raw).hexdigest() == note["sha256"]
        stored = sql_rows(host.instance/"door.sqlite3","SELECT note FROM items WHERE sha256=?", (digest,))
        assert json.loads(stored[0]["note"]) == note
        if result.get("ok"):
            assert result["markdownSha256"] == note["sha256"] and result["markdown"] == note["markdown"]
        assert host.versions(digest) and sha256(host.content(digest)).hexdigest() == digest
        with source.open("rb") as f:
            assert file_digest(f,"sha256").hexdigest() == digest
        (root/(label+".md")).write_bytes(raw)
    assert result.get("ok") and note and item["final"], summary
    return note, states


def descendant_pids(root_pid):
    rows = [tuple(map(int,l.split())) for l in subprocess.check_output(
        ["/bin/ps","-axo","pid=,ppid="],text=True).splitlines()]
    owned = {root_pid}
    while True:
        children = {pid for pid,parent in rows if parent in owned}
        if children <= owned:
            return owned - {root_pid}
        owned.update(children)


def place_source(source, target):
    # Clone on APFS so the isolated watcher does not change the original inode's ctime/link count.
    if sys.platform == "darwin":
        subprocess.run(["/bin/cp","-c",source,target],check=True)
    else:
        shutil.copyfile(source,target)


def run(root, source, mode, after_core):
    root.mkdir(mode=0o700)
    with source.open("rb") as f:
        digest = file_digest(f,"sha256").hexdigest()
    inbox = root/"inbox"
    inbox.mkdir()
    base = mode == "video"
    for name in ("MEMORY_OS_TEXT_MODEL","MEMORY_OS_SPEECH_TEXT_MODEL"):
        os.environ[name] = "gpt-6.1-terra"
    for name in ("MEMORY_OS_TEXT_ENDPOINT","MEMORY_OS_SPEECH_TEXT_ENDPOINT"):
        os.environ[name] = "https://api.openai.com/v1"
    os.environ.update(MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256="" if base else digest,
                      MEMORY_OS_ALLOWED_SHA256=digest,MEMORY_OS_ALLOWED_MODEL="gpt-6.1-terra",
                      MEMORY_OS_RESTRICT_MODEL_ACCESS="1")
    if mode=="corrupt":
        for name in ("MEMORY_OS_TEXT_MODEL","MEMORY_OS_TEXT_ENDPOINT","OPENAI_API_KEY"):
            os.environ.pop(name,None)
    audit = root/"audit"
    audit.mkdir()
    (audit/"sitecustomize.py").write_text(
        "import os\nif os.environ.get('DATA_DIR'):\n from speech_egress_audit import install\n install()\n")
    os.environ["SPEECH_ACCEPTANCE_AUDIT"] = str(root/"provider-counts.json")
    os.environ["PYTHONPATH"] = os.pathsep.join((str(audit),str(Path(__file__).resolve().parent),
                                                os.environ.get("PYTHONPATH","")))
    first = Host(root,"host")
    with first.run():
        first.ready()
        first.watch(inbox)
        place_source(source,inbox/("placement"+source.suffix))
        if mode in ("interrupt","corrupt"):
            db = first.instance/"door.sqlite3"
            until = monotonic()+1200
            while monotonic()<until:
                commits = [r for r in first.traces() if r["block"]=="SPEECH_CHECKPOINT_COMMITTED"]
                if commits:
                    last = commits[-1]
                    if last.get("core",-1) >= after_core:
                        native=descendant_pids(first.owned["pid"])
                        os.kill(first.owned["pid"],signal.SIGKILL)
                        break
                if any(e.get("result") for e in first.events()):
                    raise RuntimeError("no checkpoint trigger before terminal host result")
                sleep(.04)
            else:
                raise RuntimeError("checkpoint trigger timeout")
            until = monotonic()+8
            surviving=set(native)
            while surviving and monotonic()<until:
                live={int(pid) for pid in subprocess.check_output(
                    ["/bin/ps","-axo","pid="],text=True).split()}
                surviving &= live
                if surviving:
                    sleep(.1)
            assert not surviving,"orphaned media process"
            rows = sql_rows(db,"SELECT core,payload FROM speech_checkpoints ORDER BY core")
            assert rows and any(json.loads(r["payload"])["segments"] for r in rows)
            item = sql_rows(db,"SELECT item_id,epoch,note,convert FROM items WHERE sha256=?",(digest,))[0]
            assert item.pop("note") is None and item["convert"]=="waiting"
            report = dict(item, checkpoint_count=len(rows), last_core=rows[-1]["core"],
                          end=json.loads(rows[-1]["payload"])["end"], trigger=last,
                          child_processes_observed=len(native), surviving_children=len(surviving))
            (root/"interruption.json").write_text(json.dumps(report,indent=2))
            print("interrupted", {k:v for k,v in report.items() if k!="trigger"},flush=True)
        else:
            result = await_result(first,digest)
            note, states = export(first,source,digest,root,"base" if base else "final",result)
            if not base:
                assert states["describe"][0]=="done", states
                # A second identical placement must resolve to the existing durable epoch.
                place_source(source, inbox/("second-placement"+source.suffix))
                started=monotonic()
                while len(first.versions(digest))<2 and monotonic()-started<30:
                    sleep(.1)
                assert len(first.versions(digest))>=2
                assert first.item(digest)["note"]["sha256"]==note["sha256"]
                return
            assert states["describe"]==["skipped","speech_text_not_authorized"]
    if mode=="corrupt":
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(db)) as connection, connection:
            connection.execute("UPDATE speech_checkpoints SET payload='{}' WHERE core=0")
    os.environ["MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256"]=digest
    with Host(root,"restart",persisted=first.root).run() as resumed:
        resumed.ready()
        # The host already observes the unfinished epoch on restart (SPEC-021 C).
        result = await_result(resumed, digest, resumed.issue("again", digest) if base else None)
        final, states = export(resumed,source,digest,root,"final",result)
        if not base:
            assert resumed.trace("OBSERVATION_STARTED", digest)["via"] == "reconcile"
            assert result["itemId"] == report["item_id"] and result["epoch"] == report["epoch"]
        if mode=="corrupt":
            assert states["describe"]==["skipped","model_not_configured"]
            assert any(q["block"]=="SPEECH_CHECKPOINT_INVALIDATED" for q in resumed.traces())
        else:
            assert states["describe"][0]=="done",states
        if base:
            assert final["header"]["timeline_sha256"]==note["header"]["timeline_sha256"]
        assert not sql_rows(resumed.instance/"door.sqlite3","SELECT core FROM speech_checkpoints")


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("source",type=Path)
    parser.add_argument("mode",choices=("voice","interrupt","corrupt","video"))
    parser.add_argument("--after-core",type=int,default=1)
    args=parser.parse_args()
    run(args.root.resolve(),args.source.resolve(strict=True),args.mode,args.after_core)
