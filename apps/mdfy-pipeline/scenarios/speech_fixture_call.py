"""The invented two-voice call of SPEC-071 AC-6, made with macOS speech synthesis and ffmpeg.

Writes `call.wav` and `call.json` into a directory: the JSON holds each passage's speaker, text, `start_ms` and
`end_ms`, the duration and the SHA-256 of the recording. The recording is about 55 seconds of a short call between
two invented people who move an invented open day. It has a meeting word, two named participants and speaker
changes, so a record of a held call can be grounded in what is said. Refuses a recording outside 30-90 seconds.

Run: `uv run --locked python -B scenarios/speech_fixture_call.py NEW_DIRECTORY`. Needs `say` and `ffmpeg` on PATH.
`speak`, `assemble` and `sha` are those of `speech_fixtures_v2.py`, which this file does not change. No real voice,
person or fact: everything here is invented.
"""
import argparse
import json
from pathlib import Path
import tempfile

from speech_fixtures_v2 import assemble, sha, speak

VOICES = {"A": "Samantha", "B": "Daniel"}
RATE = 155
SAME_SPEAKER_GAP_S = 0.35
CHANGE_GAP_S = 1.6
LEAD_TAIL_S = 1.5
MIN_MS, MAX_MS = 30_000, 90_000

LINES = [
    ("A", "Hi Tom, it's Nora Vale. Thanks for taking the call."),
    ("B", "Hi Nora. Tom Ellis here. Happy to talk about the open day."),
    ("A", "The hall is booked on the seventh of March, and the stage crew cannot come that day."),
    ("B", "Then let us move the open day to the fourteenth of March."),
    ("A", "Agreed. The open day moves to the fourteenth of March."),
    ("B", "Good. Who tells the volunteers?"),
    ("A", "I will email the new date to the volunteers by Friday."),
    ("B", "Great. I will ask the hall to confirm the fourteenth."),
    ("A", "Perfect. That is everything for today."),
    ("B", "Thanks, Nora. Bye."),
    ("A", "Bye, Tom."),
]


def make_call(folder, work):
    clips = []
    for number, (who, text) in enumerate(LINES):
        wav = speak(work, f"c{number:02}", text, VOICES[who], RATE)
        gap = 0.0 if not number else (CHANGE_GAP_S if who != LINES[number - 1][0] else SAME_SPEAKER_GAP_S)
        clips.append((gap, {"id": f"c{number + 1:02}", "speaker": who, "text": text}, wav))
    path = folder / "call.wav"
    passages, duration = assemble(path, clips, LEAD_TAIL_S, LEAD_TAIL_S)
    if not MIN_MS <= duration <= MAX_MS:
        path.unlink()
        raise SystemExit(f"STOP the call lasts {duration} ms, outside {MIN_MS}-{MAX_MS} ms; nothing written")
    record = {"file": "call.wav", "duration_ms": duration, "sha256": sha(path), "voices": VOICES,
              "rate": RATE, "passages": passages}
    (folder / "call.json").write_text(json.dumps(record, indent=1) + "\n")
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    args.directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.directory) as scratch:
        record = make_call(args.directory, Path(scratch))
    print(json.dumps({"file": record["file"], "duration_ms": record["duration_ms"], "sha256": record["sha256"]}))


if __name__ == "__main__":
    main()
