"""SPEC-020 AC-9 (T-026): run the real Knowledge OS host over invented files and keep what it shows.

Starts `pnpm start` (through the `Host` class of `check_host_pipeline.py`) with an isolated data directory, registers
an inbox, places the given invented files (a text file, a PDF, a recording), waits for each host result and saves,
for each file, into WORKDIR/out:

    <label>.note.md          the note the host returned (absent when the description failed)
    <label>.item.json        the service's item (stages, reasons)
    <label>.events.json      the numbered event feed of the item
    <label>.result.json      the host's result record
    host-log.jsonl           every host log row that carries a block name (the host's relay of the module's trace)

This is a real-provider driver, run by hand outside the test suite and not by `pytest`: mode `ok` sends invented text to the
configured model.

Modes: `ok` uses the text role as configured in this process (MEMORY_OS_TEXT_MODEL, MEMORY_OS_TEXT_ENDPOINT,
OPENAI_API_KEY, and for a recording MEMORY_OS_WHISPER_MODEL); `fail` replaces the key by an invalid one, so every
description fails at the provider and the base note is kept. It prints verdicts and counts only, never note text.

    python scenarios/t026_host_acceptance.py NEW_WORKDIR --text FILE --pdf FILE [--speech FILE] [--mode ok|fail]

The offline reading of each saved note, and the reconstruction of the facts' counts from `host-log.jsonl` alone,
are done by the Verifier's drivers (see the scenario record of T-026).
"""
import argparse
import json
import os
import shutil
from hashlib import file_digest
from pathlib import Path
from time import monotonic, sleep, time

import check_host_pipeline
from check_host_pipeline import Host

# This is a real-provider driver, outside the pytest suite: the host gets this process's model settings and key
# (the key is replaced by an invalid one in `fail` mode), by the names in `MODEL_VARIABLES`, and nothing else of
# this environment beyond what `Host.run` builds by default.
Host.allow = check_host_pipeline.MODEL_VARIABLES


def place(source, target):
    shutil.copyfile(source, target)
    earlier = time() - 8
    os.utime(target, (earlier, earlier))


def wait_result(host, digest, seconds):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        for event in host.events():
            result = event.get("result")
            if result and result.get("digest") == digest:
                return result
        sleep(0.5)
    raise RuntimeError("host result timed out")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--text", type=Path, required=True)
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--speech", type=Path)
    parser.add_argument("--mode", choices=("ok", "fail"), default="ok")
    args = parser.parse_args()
    os.umask(0o077)
    work = args.workdir.resolve()
    work.mkdir()
    out = work / "out"
    out.mkdir()
    inbox = work / "inbox"
    inbox.mkdir()
    sources = {"text": args.text, "pdf": args.pdf}
    if args.speech:
        sources["speech"] = args.speech
    digests = {}
    for label, path in sources.items():
        with path.open("rb") as handle:
            digests[label] = file_digest(handle, "sha256").hexdigest()
    assert os.environ["MEMORY_OS_TEXT_ENDPOINT"] == "https://api.openai.com/v1"
    assert not os.environ.get("MEMORY_OS_PAGE_MODEL")
    if args.mode == "fail":
        os.environ["OPENAI_API_KEY"] = "invalid-key-for-the-failed-case"
    if args.speech:
        os.environ.update(MEMORY_OS_SPEECH_TEXT_MODEL=os.environ["MEMORY_OS_TEXT_MODEL"],
                          MEMORY_OS_SPEECH_TEXT_ENDPOINT=os.environ["MEMORY_OS_TEXT_ENDPOINT"],
                          MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256=digests["speech"])
    summary = {}
    with Host(work, "host").run() as host:
        host.ready()
        host.watch(inbox)
        for label, path in sources.items():
            place(path, inbox / f"{label}{path.suffix}")
        for label in sources:
            digest = digests[label]
            result = wait_result(host, digest, 40 * 60)
            item = host.item(digest)
            events = host.feed(digest)
            (out / f"{label}.item.json").write_text(json.dumps(item, indent=1, ensure_ascii=False))
            (out / f"{label}.events.json").write_text(json.dumps(events, indent=1))
            (out / f"{label}.result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False))
            note = item.get("note")
            if note:
                (out / f"{label}.note.md").write_text(note["markdown"], encoding="utf-8")
            summary[label] = {"sha256": digest, "host_ok": result.get("ok"), "reason": result.get("reason"),
                              "final": item["final"], "epoch": item["epoch"],
                              "stages": {k: [v["state"], v.get("reason")] for k, v in item["stages"].items()},
                              "note": bool(note)}
            print(label, summary[label], flush=True)
        rows = [row for row in host.traces()]
        (out / "host-log.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
        summary["host_log_rows"] = len(rows)
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps({"mode": args.mode, "host_log_rows": summary["host_log_rows"]}))


if __name__ == "__main__":
    main()
