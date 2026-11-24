"""SPEC-012 AC-5: a checkpoint prefix committed by the code BEFORE the change resumes under the new code.

Phase 1 starts the real host with the pre-change sources first on PYTHONPATH (a snapshot of the tree before
the build), places the invented meeting with the text role off, and kills the host after a committed prefix
of at least `--after-core` cores (the T-011 interruption scenario). Phase 2 starts the host again on the same
store with the changed sources and asks it to recover. Expected: `SPEECH_CHECKPOINT_RESTORED`, no
`SPEECH_CHECKPOINT_INVALIDATED`, one conversion commit in the new unit, a base note equal to the saved digest.

    python scenarios/check_t014_resume.py NEW_DIRECTORY SOURCE OLD_SRC [--after-core 72] [--expect-note-sha256 D]
"""
import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from time import monotonic, sleep

from check_host_pipeline import MODEL_VARIABLES, Host, sql_rows
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from check_watched_speech import await_result, descendant_pids, export, place_source


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("old_src", type=Path)
    parser.add_argument("--after-core", type=int, default=72)
    parser.add_argument("--expect-note-sha256")
    args = parser.parse_args(argv)
    os.umask(0o077)
    root, source = args.root.resolve(), args.source.resolve(strict=True)
    root.mkdir(mode=0o700)
    for name in [n for n in os.environ if n.startswith("MEMORY_OS_") and n != "MEMORY_OS_WHISPER_MODEL"]:
        os.environ.pop(name)
    os.environ.pop("OPENAI_API_KEY", None)
    with source.open("rb") as f:
        digest = file_digest(f, "sha256").hexdigest()
    inbox = root / "inbox"
    inbox.mkdir()
    os.environ["PYTHONPATH"] = str(args.old_src.resolve(strict=True))
    first = Host(root, "host")
    report = {}
    with first.run():
        first.ready()
        first.watch(inbox)
        place_source(source, inbox / ("placement" + source.suffix))
        until = monotonic() + 1200
        while monotonic() < until:
            commits = [r for r in first.traces() if r["block"] == "SPEECH_CHECKPOINT_COMMITTED"]
            if commits and commits[-1].get("core", -1) >= args.after_core:
                native = descendant_pids(first.owned["pid"])
                os.kill(first.owned["pid"], signal.SIGKILL)
                break
            sleep(.04)
        else:
            raise RuntimeError("no checkpoint trigger")
        sleep(3)
        rows = sql_rows(first.instance / "door.sqlite3", "SELECT core, payload FROM speech_checkpoints ORDER BY core")
        report["old_code_prefix_cores"] = len(rows)
        report["old_code_note_is_null"] = sql_rows(first.instance / "door.sqlite3", "SELECT note FROM items WHERE sha256=?", (digest,))[0]["note"] is None
        report["old_code_trigger_core"] = commits[-1]["core"]
        report["native_children_observed"] = len(native)
    os.environ.pop("PYTHONPATH")
    with Host(root, "restart", persisted=first.root).run() as resumed:
        resumed.ready()
        result = await_result(resumed, digest, resumed.issue("recover", digest))
        note, states = export(resumed, source, digest, root, "final", result)
        traces = resumed.traces()
    blocks = [t["block"] for t in traces]
    restored = [t for t in traces if t["block"] == "SPEECH_CHECKPOINT_RESTORED"]
    completed = [t for t in traces if t["block"] == "SPEECH_RECOGNITION_COMPLETED"]
    commits = [t for t in traces if t["block"] == "RESULT_COMMITTED" and t.get("step") == "convert"]
    report.update(restored=len(restored), restored_cores=restored[0].get("cores") if restored else None,
                  invalidated=blocks.count("SPEECH_CHECKPOINT_INVALIDATED"), convert_commits=len(commits),
                  completed_counts={k: completed[-1].get(k) for k in ("clipped_ends", "dropped_after_end", "alignments_dropped")} if completed else None,
                  note_sha256=note["sha256"], stages=states,
                  note_equals_expected=None if not args.expect_note_sha256 else note["sha256"] == args.expect_note_sha256)
    ok = (report["restored"] >= 1 and report["invalidated"] == 0 and report["convert_commits"] == 1
          and report["note_equals_expected"] is not False)
    report["verdict"] = "pass" if ok else "fail"
    print(json.dumps(report, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
