"""Run every advertised placement through the normal local-only host lifecycle."""
import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path

from check_host_pipeline import MODEL_VARIABLES, Host
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from check_watched_speech import await_result, export
from speech_fixtures import ffmpeg

FORMATS = {
    "ogg": ("libopus","ogg"), "oga": ("libopus","ogg"), "opus": ("libopus","ogg"),
    "wav": ("pcm_s16le","wav"), "mp3": ("libmp3lame","mp3"),
    "m4a": ("aac","ipod"), "aac": ("aac","adts"), "flac": ("flac","flac"),
    "mp4": ("aac","mp4"), "m4v": ("aac","mp4"), "mov": ("aac","mov"),
    "mkv": ("libopus","matroska"), "webm": ("libopus","webm"),
}


def run(root, phrase):
    root.mkdir()
    inbox = root/"inbox"
    inbox.mkdir()
    inputs = root/"encoded"
    inputs.mkdir()
    # This exercise must make no provider requests.
    for name in list(os.environ):
        if name.startswith(("MEMORY_OS_PAGE_", "MEMORY_OS_TEXT_", "MEMORY_OS_SPEECH_TEXT_")):
            os.environ.pop(name)
    os.environ.pop("OPENAI_API_KEY",None)
    matrix = {}
    with Host(root, "host").run() as host:
        host.ready()
        host.watch(inbox)
        for suffix,(codec,container) in FORMATS.items():
            source = inputs/("phrase."+suffix.upper())
            # Each placement has different bytes, including aliases that use the same muxer.
            index = len(matrix)
            ffmpeg("-i",phrase,"-af",f"adelay={index*40}:all=1","-c:a",codec,"-f",container,source)
            with source.open("rb") as stream:
                digest = file_digest(stream,"sha256").hexdigest()
            os.link(source,inbox/source.name)
            result = await_result(host,digest)
            matrix[suffix]={"ok":result.get("ok"),"reason":result.get("reason")}
            (root/"matrix.json").write_text(json.dumps(matrix,indent=2))
            if result.get("ok"):
                note, states = export(host,source,digest,root,suffix,result)
                assert states["describe"] == ["skipped","model_not_configured"]
                transcript = note["markdown"].split("## Transcript")[1].split("<!--")[0].casefold()
                assert "coastal survey" in transcript and "tide" in transcript
    assert all(case["ok"] for case in matrix.values()), matrix


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("opening",type=Path)
    args=parser.parse_args()
    run(args.root.resolve(),args.opening.resolve(strict=True))
