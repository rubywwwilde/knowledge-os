"""SPEC-012 AC-4 on the SAVED failing window: replay the captured reply on its saved PCM.

Two replays of the window that ended the item `media_recognition_failed` (core 118, 29.0 s of audio ending
inside a word): (1) the captured offending segment as the recognizer child's reply, through the real
`Recognition.recognize` with a stand-in reply (test process only; the service has no way to do this),
expecting the segment clipped to the audio end and `clipped_ends == 1`; (2) the real recognizer on the same
PCM, expecting success and the same clipped tail. Prints counts and times only.

    python scenarios/check_t014_replay.py DIAGNOSIS_DIRECTORY
"""
from fractions import Fraction
import json
from os import devnull
from pathlib import Path
from types import SimpleNamespace
import sys
import time

import memory_os.speech.recognizer as recognizer
from memory_os.speech.probe_decode import Clock


def main(argv=None):
    folder = Path(argv[0] if argv else sys.argv[1])
    pcm = (folder / "fail_call119.pcm").read_bytes()
    captured = json.loads((folder / "offender_call119.json").read_text())
    audio_end = Fraction(len(pcm), 32000)
    report = {"pcm_seconds": float(audio_end), "captured_segment_cs": captured[:2]}
    child = recognizer.Recognition.__new__(recognizer.Recognition)
    child.clock = Clock(time.monotonic() + 60)
    with open(devnull, "wb") as sink:
        child.proc = SimpleNamespace(stdin=sink)
        child.reply = lambda *_: [captured]
        result = recognizer.Recognition.recognize(child, pcm, Fraction(0))
    report["standin"] = {"segments": len(result), "counts": dict(result.counts),
                         "last_end_equals_audio_end": bool(result) and result[-1][1] == audio_end,
                         "last_start_s": float(result[-1][0]) if result else None}
    model = recognizer.check_model(Clock(time.monotonic() + 600))
    with recognizer.start_recognition(model, Clock(time.monotonic() + 900)) as real:
        out = real.recognize(pcm, Fraction(0))
    report["real_recognizer"] = {"converted": True, "segments": len(out), "counts": dict(out.counts),
                                 "last_end_equals_audio_end": out[-1][1] == audio_end,
                                 "last_start_s": float(out[-1][0]), "last_segment_words": len(out[-1][2].split())}
    ok = (report["standin"]["counts"]["clipped_ends"] == 1 and report["standin"]["last_end_equals_audio_end"]
          and report["real_recognizer"]["counts"]["clipped_ends"] >= 1)
    report["verdict"] = "pass" if ok else "fail"
    print(json.dumps(report, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
