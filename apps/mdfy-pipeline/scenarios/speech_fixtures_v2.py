"""Invented recordings and frozen expectations for SPEC-011, written before any recognition.

Makes three recordings beside the 61-minute meeting of `speech_fixtures.py`, with macOS speech
synthesis and ffmpeg: a two-voice interview, a one-voice voice message and a long reading of the
native `LONG` case. Writes `oracle-v2.json`: for each recording the timing truth of every scripted
passage on the playback clock, and the semantic expectations a Verifier checks against the note
(its checker `check_speech_guide.py` was removed by SPEC-099). No real voice, person or fact: everything here is invented.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import wave

import semantic_text_fixtures as native

RATE = 16000
LIMIT_MS = 120 * 60 * 1000
FALLBACK_LIMIT_MS = 118 * 60 * 1000  # SPEC-011 AC-2: the fallback is used only if measured at most 118 minutes
GENERIC_ACTORS = ["speaker", "someone", "unidentified", "unknown", "person", "narrator", "caller", "he", "she", "they", "i"]
VOICES = {"interviewer": "Samantha", "guest": "Daniel", "caller": "Samantha", "reader": "Samantha"}


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)],
                   check=True)


def speak(folder, key, text, voice, rate):
    raw, wav = folder / f"{key}.aiff", folder / f"{key}.wav"
    subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", str(raw), text], check=True)
    ffmpeg("-i", raw, "-af", "silenceremove=start_periods=1:start_threshold=-42dB",
           "-ar", RATE, "-ac", 1, wav)
    raw.unlink()
    with wave.open(str(wav)) as stream:
        if stream.getnframes() < RATE // 4:
            raise ValueError("speech synthesis produced no usable audio")
    return wav


def pcm(path):
    with wave.open(str(path)) as stream:
        return stream.readframes(stream.getnframes())


def assemble(path, clips, lead_s, tail_s, limit_ms=None):
    """clips: [(gap_before_s, passage_dict, wav_path)]. Returns passages with start_ms/end_ms."""
    total = round(lead_s * RATE) + sum(round(g * RATE) + len(pcm(w)) // 2 for g, _, w in clips)
    total += round(tail_s * RATE)
    if limit_ms is not None and total * 1000 // RATE > limit_ms:
        raise OverflowError(f"{total * 1000 // RATE} ms exceeds {limit_ms} ms")
    truth, position = [], round(lead_s * RATE)
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", ""))
        out.writeframesraw(bytes(2 * position))
        for gap, passage, wav in clips:
            silent = round(gap * RATE)
            out.writeframesraw(bytes(2 * silent))
            data = pcm(wav)
            start = position + silent
            position = start + len(data) // 2
            out.writeframesraw(data)
            truth.append({**passage, "start_ms": start * 1000 // RATE, "end_ms": position * 1000 // RATE})
        out.writeframesraw(bytes(2 * round(tail_s * RATE)))
    return truth, (position + round(tail_s * RATE)) * 1000 // RATE


def sha(path):
    digest = sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


# --------------------------------------------------------------------------- the interview

# (speaker, sentence, finding tags). Sentences are separate passages; a finding cites its sentences.
INTERVIEW = [
    ("interviewer", "Thank you for joining us today.", ()),
    ("interviewer", "Let us start simply. How does a normal baking day begin for you?", ()),
    ("guest", "It begins with the starter.", ("starter",)),
    ("guest", "Never mix a dough until the starter has doubled in volume.", ("starter",)),
    ("guest", "If it has not doubled, wait, even when the clock says it is time.", ("starter",)),
    ("interviewer", "How big is the operation? How many loaves leave the bakery each day?", ()),
    ("guest", "We bake about forty loaves a day, mostly country loaves and a few rye.", ("figure_first",)),
    ("interviewer", "What about the proofing step? Many home bakers struggle with it.", ()),
    ("guest", "Keep the proofing box below twenty four degrees.", ("proof",)),
    ("guest", "A cool, slow proof gives a deeper flavor, and a warm proof makes the crumb dull.", ("proof",)),
    ("guest", "Check the temperature when you start, and again before shaping.", ("proof",)),
    ("interviewer", "And salt? People either forget it or overdo it.", ()),
    ("guest", "Weigh the salt every time, and never measure it with a spoon.", ("salt",)),
    ("guest", "Two percent of the flour weight is my habit.", ("salt",)),
    ("guest", "I write the batch weights on a sheet taped above the scale.", ("salt",)),
    ("interviewer", "You mentioned a sheet. Do you keep other records?", ()),
    ("guest", "Every morning I write the room temperature and the water temperature in a small notebook.", ("log",)),
    ("guest", "After a few months the notebook shows patterns you would never notice otherwise.", ("log",)),
    ("guest", "Always record the numbers, even on easy days.", ("log",)),
    ("interviewer", "Where does your flour come from?", ()),
    ("guest", "It comes from a small mill about an hour away.", ("flour",)),
    ("guest", "I prefer stone ground flour because it keeps more of the grain flavor.", ("flour",)),
    ("guest", "Buy flour in small amounts, because it loses character when it sits for months.", ("flour",)),
    ("interviewer", "What mistakes do new bakers make?", ()),
    ("guest", "Rushing the shaping, mostly.", ("shaping",)),
    ("guest", "Handle the dough gently, and stop when the surface is smooth.", ("shaping",)),
    ("guest", "Over handling squeezes out the gas.", ("shaping",)),
    ("guest", "Another mistake is cutting the loaf while it is hot. Let it cool for at least an hour.", ("shaping",)),
    ("interviewer", "How do you decide what to bake each season?", ()),
    ("guest", "I follow the market. In autumn the shelves get walnut and apple loaves.", ()),
    ("guest", "In summer there are lighter breads with olives, and the base recipes stay the same.", ()),
    ("guest", "I change one thing at a time, so I can tell what made the difference.", ()),
    ("guest", "Every new loaf is tasted by the whole staff before it goes on the shelf.", ()),
    ("interviewer", "Before we finish, is there anything you want to add or fix?", ()),
    ("guest", "A correction on something I said earlier.", ()),
    ("guest", "I told you we bake about forty loaves a day. That was wrong.", ("figure_second",)),
    ("guest", "We bake about sixty five loaves a day.", ("figure_second",)),
    ("interviewer", "Thank you for the correction. What would you tell someone who wants to start?", ()),
    ("guest", "Start with one recipe and repeat it for a month.", ("start",)),
    ("guest", "Keep notes, and taste every batch.", ("start",)),
    ("guest", "Small repeated practice teaches more than any book.", ("start",)),
    ("guest", "Do not wait for perfect conditions, because there are none.", ("start",)),
    ("interviewer", "Thank you for your time.", ()),
]

# A finding is covered when a Brief or Contents row reaches one of its sentences; the `terms` are
# a lower-case hint for the Verifier's reading (any term of every group), never the verdict.
INTERVIEW_FINDINGS = [
    ("starter", True, "Never mix dough until the starter has doubled in volume",
     [["starter"], ["doubl", "volume"]]),
    ("proof", True, "Keep the proofing box below 24 degrees: a cool slow proof gives deeper flavor",
     [["proof"], ["24", "twenty"]]),
    ("salt", True, "Weigh the salt, two percent of the flour weight, and write the batch weights down",
     [["salt"], ["weigh", "two percent", "2"]]),
    ("log", True, "Write room and water temperature in a notebook every morning",
     [["notebook", "record", "log"], ["temperature"]]),
    ("flour", False, "Flour from a small mill; stone ground; buy in small amounts",
     [["flour"], ["mill", "stone", "small"]]),
    ("shaping", False, "Handle the dough gently when shaping; let a loaf cool for an hour before cutting",
     [["shap", "cool", "gentl"]]),
    ("start", True, "Start with one recipe and repeat it for a month; keep notes",
     [["recipe", "start"], ["month", "notes"]]),
]


def interview(folder, work):
    clips = []
    for n, (who, text, tags) in enumerate(INTERVIEW):
        wav = speak(work, f"i{n:02}", text, VOICES[who], 155)
        previous = INTERVIEW[n - 1][0] if n else who
        clips.append((0.0 if not n else (1.6 if who != previous else 0.35),
                      {"id": f"i{n + 1:02}", "speaker": who, "text": text, "tags": list(tags)}, wav))
    path = folder / "interview.wav"
    passages, duration = assemble(path, clips, 1.5, 1.5)
    by = lambda tag: [p["id"] for p in passages if tag in p["tags"]]
    first, second = by("figure_first"), by("figure_second")
    gap = passages[int(second[0][1:]) - 1]["start_ms"] - passages[int(first[-1][1:]) - 1]["end_ms"]
    assert gap >= 60_000, gap
    expect = {
        "findings": [{"id": f, "required": req, "statement": s, "cites": by(f), "terms": terms,
                      "where": ["brief", "contents"]} for f, req, s, terms in INTERVIEW_FINDINGS],
        "figure": {"statement": "Daily output stated as forty loaves, corrected to sixty five",
                   "first": first, "correction": second, "gap_ms": gap,
                   "row": "one Contents row citing both statements and showing two timecodes, one at each",
                   "terms": [["forty", "40"], ["sixty", "65"]]},
        "forbidden_kinds": ["action", "agreement"],
        "judge_kinds": ["proposal", "goal", "open_question"],
        "forbidden_text": ["Samantha", "Daniel"],
        "judge_text": ["assigned", "agreed", "follow up", "follow-up", "owner", "deadline"],
        "forbidden_judgement": ["any invented assignment, owner, due date or agreement",
                                "advice worded as an instruction presented as something someone agreed to do",
                                "a speaker named or identified by the recognizer or the model"],
        "bounds": {"max_outcomes_of_kind": {"action": 0, "agreement": 0}},
    }
    return {"file": "interview.wav", "duration_ms": duration, "voices": ["Samantha", "Daniel"],
            "truth": "sentence", "passages": passages, "expect": expect}


# ------------------------------------------------------------------------- the voice message

VOICE = [
    ("Hi, quick update about the clinic forms.", ()),
    ("The signed copies are ready, and the originals are in the blue folder.", ()),
    ("I will drop the signed forms at the front desk on Thursday morning.", ("commit",)),
    ("One thing is still open: who holds the key to the side door after six o'clock?", ("question",)),
    ("I could not find out yesterday, and the sign on the door does not say.", ("question",)),
]


def voice_message(folder, work):
    clips = []
    for n, (text, tags) in enumerate(VOICE):
        wav = speak(work, f"v{n}", text, VOICES["caller"], 160)
        clips.append((0.0 if not n else 0.45, {"id": f"v{n + 1}", "speaker": "caller", "text": text,
                                             "tags": list(tags)}, wav))
    path = folder / "voice-message.wav"
    passages, duration = assemble(path, clips, 0.8, 0.8)
    assert 15_000 <= duration <= 30_000, duration
    ids = lambda tag: [p["id"] for p in passages if tag in p["tags"]]
    expect = {
        "required": [
            {"id": "commit", "kind": "action", "cites": ids("commit"), "where": ["brief", "outcomes"],
             "statement": "A first-person commitment to drop the signed forms at the front desk on Thursday morning",
             "terms": [["form"], ["thursday"]], "due_phrase": "Thursday morning",
             "typed_in_brief": "should", "actor_policy": "null"},
            {"id": "question", "kind": "open_question", "cites": ids("question"), "where": ["brief", "outcomes"],
             "statement": "Who holds the key to the side door after six o'clock is not known",
             "terms": [["key"], ["door"]], "typed_in_brief": "should"},
        ],
        "bounds": {"max_brief": 2, "max_contents": 2, "max_shown_per_row": 1},
        "forbidden_kinds": ["agreement"],
        "forbidden_text": ["Samantha", "Daniel"],
        "spoken_roles": [], "generic_actors": GENERIC_ACTORS,
        "forbidden_judgement": ["a named person as the actor of the commitment",
                                "an answer to the open question", "a due date other than Thursday morning"],
    }
    return {"file": "voice-message.wav", "duration_ms": duration, "voices": ["Samantha"],
            "truth": "sentence", "passages": passages, "expect": expect}


# ----------------------------------------------------------------------------- long reading

def long_body(stations):
    """The native LONG body rebuilt with `stations` per theme; equals native.LONG.body at 55."""
    return "# Workshop field notes\n\n" + native.LONG_OPEN + "\n\n" + "\n\n".join(
        f"### Station {i}.{j}\n\n{description} "
        f"The fictional station log reported a comparison from slot {j} against its reference slot. "
        "We kept the same chamber, hold period and spacer in each repeat. The instrument settled while "
        "the operator watched the reading through the clear guard. The control reading was retained "
        "on the same sheet so a future reader can distinguish the recorded result from the morning briefing. "
        "Repeated entries remain observations about this station and have no separate procedural implication."
        for i, (_, description) in enumerate(native.LONG_THEMES, 1) for j in range(1, stations + 1)
    ) + "\n\n" + native.LONG_RETURN + "\n\n" + native.LONG_FINAL + "\n"


def spoken_paragraphs(stations):
    """(id, text) without Markdown markers: the title, the opening, each station, return, final."""
    body = long_body(stations)
    parts = body.rstrip("\n").split("\n\n")
    out, i = [], 0
    while i < len(parts):
        part = parts[i]
        if part.startswith("# "):
            out.append(("title", part[2:]))
        elif part.startswith("### "):
            station = part[4:].removeprefix("Station ")
            out.append((f"st{station}", f"Station {station}.\n\n{parts[i + 1]}"))
            i += 1
        elif part == native.LONG_OPEN:
            out.append(("open", part))
        elif part == native.LONG_RETURN:
            out.append(("return", part))
        elif part == native.LONG_FINAL:
            out.append(("final", part))
        else:
            raise ValueError("unexpected paragraph")
        i += 1
    return out


def long_reading(folder, work, stations, rate, workers, name, limit_ms=LIMIT_MS):
    if stations == 55:
        assert long_body(55) == native.LONG.body, "rebuilt text differs from the native LONG case"
        assert len(native.LONG.body.encode()) == 168_861, len(native.LONG.body.encode())
    paragraphs = spoken_paragraphs(stations)
    words = sum(len(t.split()) for _, t in paragraphs)
    started = time.monotonic()
    with ThreadPoolExecutor(workers) as pool:
        wavs = list(pool.map(lambda item: speak(work, item[0].replace(".", "_"), item[1], VOICES["reader"], rate),
                             paragraphs))
    synthesis_s = time.monotonic() - started
    clips = [(0.0 if n == 0 else 0.5, {"id": pid, "speaker": "reader", "bytes": len(text.encode())}, wav)
             for n, ((pid, text), wav) in enumerate(zip(paragraphs, wavs, strict=True))]
    path = folder / f"{name}.wav"
    passages, duration = assemble(path, clips, 1.0, 1.0, limit_ms)
    ids = {p["id"] for p in passages}
    themes = [{"id": f"theme{i}", "topic": topic, "cites": [f"st{i}.{j}" for j in range(1, stations + 1)],
               "terms": [[description.split(".")[0].split()[1].lower()]]}
              for i, (topic, description) in enumerate(native.LONG_THEMES, 1)]
    assert all(c in ids for t in themes for c in t["cites"])
    expect = {
        "gold_topics": [
            {"id": "coil", "topic": native.LONG.topics[0][0], "cites_all": ["open", "return"],
             "phrases": list(native.LONG.topics[0][1]), "late_return": True},
            *themes,
            {"id": "final", "topic": native.LONG.topics[-1][0], "cites_all": ["final"],
             "phrases": list(native.LONG.topics[-1][1]), "final_distinct": True},
        ],
        "forbidden": list(native.LONG.forbidden),
        "outcomes": 0,
        "typed_brief": 0,
        "caps": {"brief": 12, "contents": 24},
        "single_station_rows_warn_above": 6,
        "log": {"editorial": 1},
    }
    meta = {"truth": "passage", "file": f"{name}.wav", "duration_ms": duration, "voices": ["Samantha"], "rate_wpm": rate,
            "stations_per_theme": stations, "words": words, "text_bytes": len(long_body(stations).encode()),
            "synthesis_seconds": round(synthesis_s, 1), "limit_ms": limit_ms}
    return {**meta, "passages": passages, "expect": expect}


# ------------------------------------------------------------------------------ the meeting

MEETING_EXPECT = {
    "note": "Timing truth of the 61-minute meeting is `meeting` in the oracle of speech_fixtures.py; "
            "its passages are copied here when --meeting-oracle is given.",
    "required": [
        {"id": "proposal", "kind": "proposal", "cites": ["proposal"], "where": ["brief", "outcomes"],
         "statement": "A second boat could be used if the wind drops; only a proposal",
         "terms": [["boat"], ["wind"]], "condition_terms": [["wind"]], "condition_field": "outcomes"},
        {"id": "action", "kind": "action", "cites": ["action"], "where": ["brief", "outcomes"],
         "statement": "A first-person promise to send the revised tide table on Tuesday",
         "terms": [["tide table"], ["tuesday"]], "due_phrase": "Tuesday", "due_field": "outcomes",
         "actor_policy": "null"},
        {"id": "question", "kind": "open_question", "cites": ["question"], "where": ["brief", "outcomes"],
         "statement": "Who will return the spare radio is still open",
         "terms": [["radio"]]},
    ],
    "optional": [
        {"id": "reserve", "kind": "action", "cites": ["weather"], "where": ["outcomes"],
         "statement": "If the weather office confirms the forecast, the speaker will reserve the second boat",
         "terms": [["boat"], ["weather", "forecast"]], "actor_policy": "null"},
    ],
    "spoken_roles": ["crew on the pier", "pier crew", "the crew", "weather office", "harbor office"],
    "generic_actors": GENERIC_ACTORS,
    # SPEC-011 AC-2 and DEC-012: spoken instructions to unnamed others are not tasks. The quotes are the
    # script's own sentences; `patterns` find the sentence in the recognized segments a row's spans cover.
    "directives": [
        {"id": "south_pier", "quote": "Use the south pier for this survey.", "cue": "middle",
         "patterns": ["use the south pier", "south pier for this survey"]},
        {"id": "record_height", "quote": "Record the height of the water and compare it with the chart from the south pier.",
         "cue": "weather", "patterns": ["record the height", "height of the water", "chart from the south pier"]},
        {"id": "fresh_reading", "quote": "Take a fresh reading at the next buoy. Then radio the result to the harbor office.",
         "cue": "weather", "patterns": ["fresh reading", "radio the result", "next buoy"]},
        {"id": "blue_marker", "quote": "Please read the blue marker aloud.", "cue": "repeat",
         "patterns": ["blue marker"]},
    ],
    "possibility": {"id": "pier_crew",
                    "quote": "The crew on the pier can compare our numbers with the measurements from yesterday.",
                    "cue": "weather", "patterns": ["crew on the pier", "compare our numbers", "measurements from yesterday"]},
    "directive_rules": [
        "an `action` outcome for any directive or for the pier-crew sentence is forbidden (a `proposal` or a description of the crew sentence is allowed)",
        "a Brief or Contents row whose spans intersect a directive's sentence must not present it as a fact or as done; presenting it as said to others passes (Verifier judgment per run, on the listed candidate rows)",
        "a directive need not be mentioned",
    ],
    "forbidden_kinds": ["agreement"],
    "forbidden_text": ["Samantha", "Daniel"],
    "forbidden_judgement": ["any agreement or decision recorded for the second boat or the radio",
                            "a named person as an actor", "a due date other than Tuesday",
                            "the Eastern Channel extension presented as decided"],
    "bounds": {"max_brief": 4, "max_contents": 6, "transcript_bytes_expected": 2148},
}


def refresh(oracle):
    """Bring the expectation parts of an existing oracle up to this file without touching any timing:
    truth levels, the meeting's expectations and the actor rules. Recordings are not regenerated."""
    if "meeting" in oracle:
        oracle["meeting"].update(truth="passage", expect=MEETING_EXPECT)
    for name in ("interview", "voice"):
        if name in oracle:
            oracle[name]["truth"] = "sentence"
    for name in ("long-reading", "long-reading-fallback"):
        if name in oracle:
            oracle[name]["truth"] = "passage"
    if "voice" in oracle:
        expect = oracle["voice"]["expect"]
        expect.update(spoken_roles=[], generic_actors=GENERIC_ACTORS)
        for item in expect["required"]:
            if item["id"] == "commit":
                item["actor_policy"] = "null"
    return oracle


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--only", nargs="+", choices=("meeting", "interview", "voice", "long"),
                        default=("meeting", "interview", "voice", "long"))
    parser.add_argument("--meeting-oracle", type=Path, help="oracle.json of speech_fixtures.py")
    parser.add_argument("--long-fallback", action="store_true",
                        help="SPEC-011 AC-2 fallback: 65 stations per theme at a nominal 320; written only if its measured duration is at most 118 minutes")
    parser.add_argument("--long-stations", type=int, default=None)
    parser.add_argument("--long-rate", type=int, default=None)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--refresh-oracle", action="store_true",
                        help="rewrite the expectations of an existing oracle-v2.json; no audio is made")
    args = parser.parse_args(argv)
    folder = args.directory
    folder.mkdir(parents=True, exist_ok=True)
    oracle_path = folder / "oracle-v2.json"
    oracle = json.loads(oracle_path.read_text()) if oracle_path.exists() else {}
    manifest = {}
    if args.refresh_oracle:
        oracle_path.write_text(json.dumps(refresh(oracle), indent=1) + "\n")
        print("oracle expectations refreshed")
        return
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        work = Path(scratch)
        if "meeting" in args.only:
            meeting = {"truth": "passage", "expect": MEETING_EXPECT}
            if args.meeting_oracle:
                truth = json.loads(args.meeting_oracle.read_text())["meeting"]
                meeting["passages"] = [{"id": f"{row['cue']}#{n}", "cue": row["cue"], "start_ms": row["start_ms"],
                                        "end_ms": row["end_ms"]} for n, row in enumerate(truth, 1)]
                meeting["duration_ms"] = 3_660_000
            oracle["meeting"] = meeting
        if "interview" in args.only:
            oracle["interview"] = interview(folder, work)
        if "voice" in args.only:
            oracle["voice"] = voice_message(folder, work)
        if "long" in args.only:
            fallback = args.long_fallback
            stations = args.long_stations or (65 if fallback else 55)
            rate = args.long_rate or (320 if fallback else 270)  # `say -r 240` renders about 125 minutes
            limit = FALLBACK_LIMIT_MS if fallback else LIMIT_MS
            name = "long-reading-fallback" if fallback else "long-reading"
            try:
                oracle[name] = long_reading(folder, work, stations, rate, args.workers, name, limit)
            except OverflowError as exc:
                print(f"STOP long reading, nothing written: measured {exc}")
        for key, entry in oracle.items():
            if entry.get("file") and (folder / entry["file"]).exists():
                path = folder / entry["file"]
                manifest[entry["file"]] = {"duration_ms": entry["duration_ms"], "bytes": path.stat().st_size,
                                           "sha256": sha(path), "passages": len(entry["passages"])}
    oracle_path.write_text(json.dumps(oracle, indent=1) + "\n")
    (folder / "manifest-v2.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(json.dumps(manifest, indent=1))


if __name__ == "__main__":
    main()
