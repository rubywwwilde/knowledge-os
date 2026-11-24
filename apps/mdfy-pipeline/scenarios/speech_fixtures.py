"""Prepare scripted playback-clock oracles before running the watched speech route."""
import argparse
import json
from pathlib import Path
import subprocess
import wave

RATE = 16000


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args],
                   check=True)


def speak(root, key, text, voice):
    raw = root / (key + ".aiff")
    subprocess.run(["say", "-v", voice, "-r", "160", "-o", raw, text], check=True)
    wav = root / (key + ".wav")
    ffmpeg("-i", raw, "-af", "silenceremove=start_periods=1:start_threshold=-42dB",
           "-ar", str(RATE), "-ac", "1", wav)
    with wave.open(str(wav)) as stream:
        pcm = stream.readframes(stream.getnframes())
    if len(pcm) < RATE:
        raise ValueError("TTS produced no usable audio")
    return pcm


def track(path, entries, length):
    truth, pos = [], 0
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", ""))
        for start, key, pcm in sorted(entries):
            sample = round(start * RATE)
            if sample < pos:
                raise ValueError(f"phrase overlaps its predecessor: {key}")
            out.writeframesraw(bytes(2 * (sample - pos)))
            out.writeframesraw(pcm)
            pos = sample + len(pcm) // 2
            truth.append(dict(cue=key, start_ms=sample*1000//RATE, end_ms=pos*1000//RATE))
        if length * RATE < pos:
            raise ValueError("cue exceeds timeline")
        out.writeframesraw(bytes(2 * (length * RATE - pos)))
    return truth


def prepare(root):
    root.mkdir(parents=True, exist_ok=True)
    dialogue = {
        "opening": "Welcome to the coastal survey. Today we are checking the tide gauges.",
        "repeat": "Please read the blue marker aloud.",
        "proposal": "We could use a second boat if the wind drops. That is only a proposal.",
        "action": "I will send the revised tide table on Tuesday.",
        "middle": "The north pier is closed for repairs. Use the south pier for this survey.",
        "question": "Who will return the spare radio? That question is still open.",
        "end": "The final reading is seven meters. The survey is complete.",
        "video_first": "The yellow beacon marks the entrance.",
        "video_last": "The green light means the bridge is ready.",
        "decoy": "Invisible elephants dance on the platform.",
    }
    long_text = ("The first survey boat crossed the harbor before sunrise. "
                 "We checked the ropes and inspected the tide gauge before leaving the dock. "
                 "When we reached the first buoy, the current had already started to turn. "
                 "Record the height of the water and compare it with the chart from the south pier. "
                 "If the weather office confirms the forecast, I will reserve the second boat. "
                 "Until we hear from the weather office, the second boat is only an option. "
                 "Take a fresh reading at the next buoy. Then radio the result to the harbor office. "
                 "The crew on the pier can compare our numbers with the measurements from yesterday. "
                 "After that we can decide whether to extend the survey to the eastern channel.")
    dialogue["weather"] = long_text
    clips = {key: speak(root, key, text, "Daniel" if key in {"action","middle","question"} else "Samantha")
             for key, text in dialogue.items()}
    plan = [(2,"opening"), (14,"weather"), (85,"repeat"), (160,"proposal"), (310,"action"),
            (620,"question"), (900,"repeat"), (1300,"proposal"), (1650,"action"), (1800,"middle"),
            (2110,"weather"), (2650,"question"), (2970,"action"), (3250,"middle"), (3590,"repeat"),
            (3654,"end")]
    truth = {"script": dialogue, "meeting": track(root/"survey.wav", [(s,k,clips[k]) for s,k in plan], 3660)}
    selected = root/"chosen.wav"
    v = track(selected, [(1,"video_first",clips["video_first"]), (14,"video_last",clips["video_last"])], 18)
    truth["video"] = [dict(row, start_ms=row["start_ms"]+2000, end_ms=row["end_ms"]+2000) for row in v]
    subtitle = root/"bait.srt"
    subtitle.write_text("1\n00:00:02,000 --> 00:00:04,000\nA silver cactus opens the vault.\n")
    # PCM packets stay on their original clock across the discarded silent interval.
    ffmpeg("-f","lavfi","-i","color=c=orange:s=160x90:r=5:d=20",
           "-i",root/"decoy.wav","-itsoffset","2","-i",selected,"-i",subtitle,
           "-filter_complex","[2:a]asetnsamples=n=320:p=0,aselect='not(between(t,8,12))'[chosen]",
           "-map","0:v","-map","1:a","-map","[chosen]","-map","3:s","-c:v","mpeg4",
           "-c:a","pcm_s16le","-c:s","srt","-disposition:a:0","0","-disposition:a:1","default",
           root/"bridge.mkv")
    (root/"oracle.json").write_text(json.dumps(truth, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    prepare(parser.parse_args().directory)
