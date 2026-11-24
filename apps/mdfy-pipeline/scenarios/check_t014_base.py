"""SPEC-012 AC-3: convert a recording again with the text role OFF and export its base note.

The real host, a fresh data directory, one placement, no model request. Leaves `base.md`, `host/stderr`
(the host's log, with `SPEECH_RECOGNITION_COMPLETED`) and prints the base digest and the header digests.

    python scenarios/check_t014_base.py NEW_DIRECTORY SOURCE
"""
import json
import os
from pathlib import Path
import sys

from check_host_pipeline import MODEL_VARIABLES, Host
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from check_watched_speech import await_result, export, place_source
from hashlib import file_digest
import speech_note_reader as reader


def main(argv=None):
    root, source = (Path(a) for a in (argv or sys.argv[1:3]))
    os.umask(0o077)
    root = root.resolve()
    root.mkdir(mode=0o700)
    for name in [n for n in os.environ if n.startswith("MEMORY_OS_") and n != "MEMORY_OS_WHISPER_MODEL"]:
        os.environ.pop(name)
    os.environ.pop("OPENAI_API_KEY", None)
    with source.open("rb") as f:
        digest = file_digest(f, "sha256").hexdigest()
    inbox = root / "inbox"
    inbox.mkdir()
    host = Host(root, "host")
    with host.run():
        host.ready()
        host.watch(inbox)
        place_source(source, inbox / ("placement" + source.suffix))
        result = await_result(host, digest)
        note, states = export(host, source, digest, root, "base", result)
    parsed = reader.read_speech_note(note["markdown"].encode())
    print(json.dumps({"note_sha256": note["sha256"], "transcript_sha256": parsed["header"]["transcript_sha256"],
                      "timeline_sha256": parsed["header"]["timeline_sha256"], "stages": states,
                      "segments": len(parsed["segments"])}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
