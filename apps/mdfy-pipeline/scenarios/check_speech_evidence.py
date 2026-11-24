"""Compare a watched export with its separately authored timeline and service logs."""
import argparse
import html
import json
from pathlib import Path
import re

from check_host_pipeline import json_lines


def entries(markdown):
    text = markdown.split("## Transcript\n\n",1)[1].split("\n\n",1)[0]
    rows = [html.unescape(s.split(") ",1)[1]) for s in text.splitlines()]
    ranges = re.findall(r"^s(\d+) (\d+) (\d+) (\d+) (\d+)$",markdown,re.M)
    assert len(rows)==len(ranges)
    return [(int(a),int(b),r) for r,(_,a,b,_,_) in zip(rows,ranges,strict=True)]


def check_oracle(segments,truth,kind):
    phrases = {
        "opening":"coastal survey","weather":"first survey boat","repeat":"blue marker",
        "proposal":"second boat","action":"revised tide table","middle":"north pier",
        "question":"spare radio","end":"final reading","video_first":"yellow beacon",
        "video_last":"green light",
    }
    checks=[]
    for region in truth[kind]:
        start,end = region["start_ms"],region["end_ms"]
        phrase = phrases[region["cue"]]
        heard = [(lo,hi,text) for lo,hi,text in segments if hi>start and lo<end]
        spoken = " ".join(re.findall(r"\w+"," ".join(t for _,_,t in heard).casefold()))
        # Recognizers sometimes spell compound nouns as one word.
        supported = phrase in spoken or phrase.replace(" ","") in spoken.replace(" ","")
        nearest = min((lo for lo,_,_ in heard),key=lambda lo:abs(lo-start),default=None)
        passed = supported and nearest is not None and abs(nearest-start)<=1000
        checks.append(dict(cue=region["cue"],expected_ms=start,actual_ms=nearest,
                           delta_ms=None if nearest is None else nearest-start,passed=passed))
    return checks


def recovery(folder):
    snapshots = json.loads((folder/"interruption.json").read_text())
    first = json_lines(folder/"host"/"stderr")
    resumed = json_lines(folder/"restart"/"stderr")
    def get(rows,name):
        return [e for e in rows if e["block"]==name and e.get("item_id")==snapshots["item_id"]]
    original = get(first,"START_COMMITTED")
    restarts = get(resumed,"START_COMMITTED")
    restore, = get(resumed,"SPEECH_CHECKPOINT_RESTORED")
    commits = get(first,"SPEECH_CHECKPOINT_COMMITTED")+get(resumed,"SPEECH_CHECKPOINT_COMMITTED")
    assert len(original)==1 and original[0]["unit"]!=restore["unit"]
    assert any(e["unit"]==restore["unit"] for e in restarts)
    assert restore["cores"]==snapshots["checkpoint_count"] and snapshots["epoch"]==restore["epoch"]
    assert [c["core"] for c in commits]==list(range(len(commits)))
    windows=get(resumed,"SPEECH_CORE_READY")
    assert len(windows)==len(commits) and windows[0]["start_us"]==0
    assert all(a["end_us"]==b["start_us"] for a,b in zip(windows,windows[1:]))
    assert not get(first,"RESULT_COMMITTED")
    results=get(resumed,"RESULT_COMMITTED")
    assert len(results)==2 and all(q["outcome"]=="done" for q in results)
    context, = get(resumed,"SPEECH_RESUME_CONTEXT")
    assert context["core"]==restore["cores"]-1 and context["unit"]==restore["unit"]
    first_new = windows[restore["cores"]]
    first_voiced = next((w for w in windows[restore["cores"]:] if w["voiced"]),None)
    return dict(epoch=restore["epoch"],old_unit=original[0]["unit"],new_unit=restore["unit"],
                last_core=restore["cores"]-1,reused=restore["cores"],segments=restore["segments"],
                seam_core_start_ms=windows[restore["cores"]-1]["start_ms"],resume_ms=first_new["start_ms"],
                first_new_core=first_new["core"],context_recognition_calls=context["recognition_calls"],
                first_new_voiced_core=first_voiced["core"] if first_voiced else None,
                first_new_voiced_core_start_ms=first_voiced["start_ms"] if first_voiced else None,
                end_ms=windows[-1]["end_ms"],cores=len(windows),
                convert_ms=results[0]["ms"],describe_ms=results[1]["ms"])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("oracle",type=Path)
    parser.add_argument("kind",choices=["meeting","video"])
    args=parser.parse_args()
    checks=check_oracle(entries((args.folder/"final.md").read_text()),json.loads(args.oracle.read_text()),args.kind)
    report={"timing":checks}
    if args.kind=="meeting":
        report["recovery"]=recovery(args.folder)
    print(json.dumps(report,indent=2))
    assert all(row["passed"] for row in checks)
