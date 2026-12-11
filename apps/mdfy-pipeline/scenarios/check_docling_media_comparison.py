"""Compare canonical speech and local Docling VTT evidence on watched synthetic media."""

import argparse
import importlib
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from time import monotonic
from uuid import uuid4

from check_docling_comparison import (
    ROOT, RssSampler, check_out, independent_commit, local_environment, markdown_boundaries, require, service,
)
from check_speech_formats import FORMATS
from memory_os.converters.docling_media_trial import Held, receipt_name, read_receipt
from memory_os.notes import split_note
from memory_os.speech.timeline import read_base
from speech_fixtures import ffmpeg, prepare as build_speech


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def originals(root, selected):
    frozen = root / "originals"
    speech = root / "speech-oracle"
    frozen.mkdir()
    build_speech(speech)
    labels = {f"phrase.{suffix.upper()}" for suffix in FORMATS}
    labels.update({"bridge.mkv", "silent.wav", "no-audio.mp4", "malformed.opus"})
    if selected:
        require(set(selected) <= labels, "unknown_media_fixture")
        labels &= set(selected)
    for number, (suffix, (codec, container)) in enumerate(FORMATS.items()):
        name = f"phrase.{suffix.upper()}"
        if name in labels:
            ffmpeg("-i", speech / "opening.wav", "-af", f"adelay={number * 40}:all=1",
                   "-c:a", codec, "-f", container, frozen / name)
    if "bridge.mkv" in labels:
        (frozen / "bridge.mkv").write_bytes((speech / "bridge.mkv").read_bytes())
    if "silent.wav" in labels:
        ffmpeg("-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", "2", frozen / "silent.wav")
    if "no-audio.mp4" in labels:
        ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=160x90:r=5:d=2", "-an", "-c:v", "mpeg4",
               frozen / "no-audio.mp4")
    if "malformed.opus" in labels:
        (frozen / "malformed.opus").write_bytes(b"OggS\x00\x02\x00corrupt invented audio")
    require({path.name for path in frozen.iterdir()} == labels, "media_corpus_incomplete")
    return [(path, sha256(path.read_bytes()).hexdigest()) for path in sorted(frozen.iterdir())]


def host_hints(corpus):
    source = ROOT.parent / "server/src/FolderWatch.ts"
    js = 'import {hintOfName} from ' + json.dumps(source.as_uri()) + ';'
    hints = subprocess.run(
        ["node", "--disable-warning=ExperimentalWarning", "--input-type=module", "-e",
         js + 'console.log(JSON.stringify(process.argv.slice(1).map(name => hintOfName(name))))',
         *(path.name for path, _ in corpus)], capture_output=True, text=True, check=True, timeout=30)
    routes = json.loads(hints.stdout)
    require(routes == ["media"] * len(corpus), "host_media_hint_mismatch")
    return dict(zip((path.name for path, _ in corpus), routes, strict=True))


def strict_replay(assembler, body, report, folder):
    chunks = report["chunks"]
    plan = assembler.boundary_plan(body, chunks, markdown_boundaries)
    starts = plan["required_starts"]
    heading = body.index(b"## Transcript")
    require(starts == [0, heading], "media_heading_transitions_changed")

    def proposal(cuts):
        return json.dumps({"fields": {"doc_type": "document", "summary": "Fictional coastal survey."},
                           "fragment_starts": cuts})

    output = assembler.assemble(body, proposal(starts), plan)
    verdict, recovered = check_out(body, output, chunks)
    require(verdict["status"] == "pass" and recovered == body, "media_strict_byte_mismatch")
    blocked = [[0]]
    spoken = [row for row in report["items"] if row["location"].get("origin") == "local_asr"]
    if len(spoken) >= 2:
        cut = spoken[1]["start_byte"]
        require(cut not in markdown_boundaries(body), "adjacent_spoken_row_has_unexpected_boundary")
        blocked.append([0, heading, cut])
    for bad in blocked:
        try:
            assembler.assemble(body, proposal(bad), plan)
        except ValueError:
            continue
        raise AssertionError("altered_media_cut_accepted")
    injected = output.replace(b"<!--mdfy-v3-0-close-f1-->\n", b"<!--mdfy-v3-0-close-f1-->\n\n", 1)
    require(injected != output and check_out(body, injected, chunks)[0]["status"] == "fail",
            "unanchored_extra_byte_accepted")
    (folder / "SOURCE").write_bytes(body)
    write_json(folder / "CHUNKS.json", chunks)
    (folder / "OUT.controlled").write_bytes(output)
    return {"required_starts": starts, "refused_proposals": len(blocked), "source_bytes": len(body)}


def check_timeline(path, markdown, key, root):
    header, _, segments = read_base(markdown, expected_digest=key)
    folded = " ".join(segment.text.casefold() for segment in segments)
    if path.name == "bridge.mkv":
        require(header["audio_stream"] == 2, "selected_original_track_changed")
        require("yellow beacon" in folded and "bridge is ready" in folded
                and all(bait not in folded for bait in ("elephants", "silver cactus", "orange")),
                "wrong_video_material")
        oracle = json.loads((root / "speech-oracle/oracle.json").read_bytes())["video"]
        for phrase, cue in zip(("yellow beacon", "bridge is ready"), oracle, strict=True):
            matches = [segment for segment in segments if phrase in segment.text.casefold()]
            require(matches and abs(matches[0].start_ms - cue["start_ms"]) <= 1000, "video_playhead_offset_changed")
        require(all(row.end_ms <= 8000 or row.start_ms >= 12020 for row in segments), "video_gap_collapsed")
    else:
        require("coastal survey" in folded and "tide" in folded, "scripted_speech_fixture_changed")
    return header, segments


def arm(root, args, fixture, candidate):
    path, key = fixture
    arm_name = "candidate" if candidate else "reference"
    folder = root / arm_name / path.name
    folder.mkdir(parents=True)
    environment = local_environment()
    environment.update(MEMORY_OS_WHISPER_MODEL=str(args.whisper_model), MEMORY_OS_WHISPER_GPU=str(int(args.gpu)))
    receipts = folder / "receipts"
    if candidate:
        receipts.mkdir()
        write_json(receipts / "allow.json", {key: {"kind": "media", "mode": "local-media"}})
        environment.update(MEMORY_OS_T325_DIRECTORY=str(receipts), MEMORY_OS_T325_PYTHON=str(args.docling_python),
                           MEMORY_OS_T325_TOKENIZER=str(args.tokenizer))
    results = []
    with service(folder, environment) as api:
        previous = None
        for phase in ("cold", "warm"):
            evidence = folder / phase
            evidence.mkdir(parents=True)
            with RssSampler(api.process.pid, 0.1) as sampler:
                started = monotonic()
                if phase == "cold":
                    intake = evidence / "host-blob"
                    intake.write_bytes(path.read_bytes())
                    offered = api.call("POST", "/v1/notes", {"path": str(intake), "format": "media",
                        "expected_sha256": key, "wait_seconds": 0})
                else:
                    offered = api.call("POST", f"/v1/notes/{key}/again", {"wait_seconds": 0})
                note = api.final(key, None if previous is None else previous["epoch"], args.timeout)
                changes = api.changes(key)
                took = round((monotonic() - started) * 1000)
            commit = independent_commit(folder / "instance", note, changes, previous)
            previous = commit
            for label, value in (("offer", offered), ("note", note), ("changes", changes), ("rss", sampler.report())):
                write_json(evidence / (label + ".json"), value)
            entry = {"fixture": path.name, "arm": arm_name, "phase": phase, "wall_ms": took, **commit,
                     "peak_rss_bytes": sampler.report()["peak_combined_rss_bytes"], "worker": "not_run",
                     "reason": note["stages"]["convert"].get("reason")}
            has_speech = path.name not in {"silent.wav", "no-audio.mp4", "malformed.opus"}
            require((commit["committed_convert"] == "done") == has_speech, "unexpected_media_terminal")
            if has_speech:
                require(note["stages"]["describe"]["reason"] == "model_not_configured", "description_did_not_stay_local")
                markdown = note["note"]["markdown"]
                header, segments = check_timeline(path, markdown, key, root)
                entry.update(stream=header["audio_stream"], duration_ms=header["duration_ms"],
                             timeline_sha256=header["timeline_sha256"], cues=len(segments),
                             note_sha256=note["note"]["sha256"])
                if candidate:
                    with closing(sqlite3.connect((folder / "instance/door.sqlite3").as_uri() + "?mode=ro",
                                                 uri=True)) as db:
                        raw = db.execute("SELECT provenance FROM items WHERE item_id=?", (note["item_id"],)).fetchone()[0]
                    provenance = json.loads(raw)
                    report = read_receipt(receipts, key, commit["epoch"], commit["unit"], markdown, provenance)
                    body = split_note(markdown)[1].encode()
                    report_path = receipts / receipt_name(key, commit["epoch"], commit["unit"])
                    require(report_path.is_file() and report["status"] == "ready", report.get("reason") or "media_trial_held")
                    require(sum(row["location"].get("origin") == "local_asr" for row in report["items"]) == len(segments),
                            "unexpected_vtt_cue_count")
                    require(report["metrics"]["worker_egress"]["requests"] == 0, "worker_external_request")
                    write_json(evidence / "receipt.json", report)
                    entry.update(worker="ready", strict=strict_replay(args.assembler, body, report, evidence))
                    try:
                        read_receipt(receipts, key, commit["epoch"], str(uuid4()), markdown, provenance)
                    except Held:
                        pass
                    else:
                        raise AssertionError("receipt_accepted_wrong_unit")
            elif candidate:
                require(not list(receipts.glob(key + ".*.json")), "receipt_for_native_refusal")
            results.append(entry)
            write_json(folder / "partial.json", results)
    log = (folder / "service.log").read_bytes()
    require(b"[PAGE_MODEL_STARTED]" not in log and b"[PROVIDER_CALL]" not in log, "external_model_call")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    for name in ("whisper-model", "docling-python", "tokenizer", "assembler"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--only", action="append")
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    args.docling_python = args.docling_python.absolute()
    require(args.docling_python.is_file(), "docling_interpreter_missing")
    for name in ("whisper_model", "tokenizer", "assembler"):
        setattr(args, name, getattr(args, name).resolve(strict=True))
    root = args.directory.resolve()
    root.mkdir(exist_ok=False)
    corpus = originals(root, args.only)
    write_json(root / "manifest.json", {"hints": host_hints(corpus), "origins": {path.name: key for path, key in corpus}})
    sys.path.insert(0, str(args.assembler))
    try:
        args.assembler = importlib.import_module("assemble_out")
    finally:
        sys.path.pop(0)
    results = {False: [], True: []}
    with ThreadPoolExecutor(max_workers=3) as pool:
        runs = [(candidate, pool.submit(arm, root, args, fixture, candidate))
                for fixture in corpus for candidate in (False, True)]
        for candidate, future in runs:
            results[candidate].extend(future.result())
    reference, candidate = results[False], results[True]
    for before, after in zip(reference, candidate, strict=True):
        require((before["fixture"], before["phase"], before.get("note_sha256"), before.get("timeline_sha256"))
                == (after["fixture"], after["phase"], after.get("note_sha256"), after.get("timeline_sha256")),
                "note_or_playback_bytes_changed_across_arms")
        require(before["committed_convert"] == after["committed_convert"] and before["reason"] == after["reason"],
                "native_refusal_changed_across_arms")
    write_json(root / "run.json", {"reference": reference, "candidate": candidate, "egress": 0})
    print(json.dumps({"attempts": len(reference) + len(candidate), "fixtures": len(corpus),
                      "candidate_ready": sum(row["worker"] == "ready" for row in candidate)}))


if __name__ == "__main__":
    main()
