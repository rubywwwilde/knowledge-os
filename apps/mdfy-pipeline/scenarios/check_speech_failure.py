"""SPEC-011 AC-6: skips and failures keep the base. Runs the real host over the invented meeting.

Each case starts the real host (`pnpm start`), registers a folder, places the recording, waits for the
final result and reads the item, the event feed, the host log and the provider's counts. Cases that need a
text provider use `speech_controlled_provider.py` on loopback through the ordinary endpoint settings; the
service has no switch. Cases: role-off, unlisted, unreachable, unavailable (503), over-cap-overview,
over-cap-chapters, review-over-cap, duplicate-brief and over-cap-overview-once. The first case to run also
supplies the base note and with it the caps.

SPEC-065 amends AC-6: the service asks a rejected synthesis answer once more. An over-cap final answer
given to the request and to its one retry (the provider's `--tamper-answers 2`, used by over-cap-overview and
over-cap-chapters) fails `section_map_invalid` after exactly two requests; given once (`--tamper-answers 1`,
over-cap-overview-once) it is absorbed and the description is done.

Needs: the pinned Whisper weights (MEMORY_OS_WHISPER_MODEL), and for the five cases that tamper (every one
that forwards upstream) an upstream
Chat Completions endpoint and its key in OPENAI_API_KEY of THIS process (the host never receives the key;
only the provider process does). Prints verdicts and counts only.

    python scenarios/check_speech_failure.py NEW_DIRECTORY SOURCE.wav \\
        --upstream https://api.openai.com/v1 --upstream-model MODEL [--only CASE ...]
"""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from time import monotonic, sleep

from check_host_pipeline import MODEL_VARIABLES, Host
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from check_watched_speech import await_result, export, place_source
import speech_note_reader as reader

HERE = Path(__file__).resolve().parent
CASES = ("role-off", "unlisted", "unreachable", "unavailable", "over-cap-overview", "over-cap-chapters",
         "review-over-cap", "duplicate-brief", "over-cap-overview-once")
OVER_CAP = {"over-cap-overview": 2, "over-cap-chapters": 2, "over-cap-overview-once": 1}  # tampered answers
EXPECT = {
    "role-off": ("skipped", {"model_not_configured"}),
    "unlisted": ("skipped", {"speech_text_not_authorized"}),
    "unreachable": ("failed", {"model_unreachable"}),
    "unavailable": ("failed", {"model_refused", "model_unreachable"}),
    "over-cap-overview": ("failed", {"section_map_invalid"}),
    "over-cap-chapters": ("failed", {"section_map_invalid"}),
    "review-over-cap": ("failed", {"section_map_limit"}),
    "duplicate-brief": ("done", {"described"}),
    "over-cap-overview-once": ("done", {"described"}),
}
SKIP_EVENT, FAIL_EVENT = "SPEECH_DESCRIPTION_SKIPPED", "MEDIA_BOUNDARY_FAILED"


def closed_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def start_provider(args, case, folder, caps):
    mode = {"unavailable": "unavailable", "duplicate-brief": "duplicate-review",
            "over-cap-overview-once": "over-cap-overview"}.get(case, case)
    command = [sys.executable, "-B", str(HERE / "speech_controlled_provider.py"), "--mode", mode,
               "--counts", str(folder / "provider-counts.jsonl"), "--cap-brief", str(caps[0]),
               "--cap-contents", str(caps[1]), "--key-env", "UPSTREAM_KEY"]
    if case in OVER_CAP:
        command += ["--tamper-answers", str(OVER_CAP[case])]
    if mode != "unavailable":
        command += ["--upstream", args.upstream]
        if args.upstream_model:
            command += ["--upstream-model", args.upstream_model]
    environment = dict(os.environ)
    environment["UPSTREAM_KEY"] = os.environ.get("OPENAI_API_KEY", "")
    process = subprocess.Popen(command, stdout=subprocess.PIPE, env=environment, text=True,
                               cwd=str(HERE))
    return process, json.loads(process.stdout.readline())["base_url"]


def provider_calls(folder):
    path = folder / "provider-counts.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def configure(case, digest, base_url):
    for name in [n for n in os.environ if n.startswith("MEMORY_OS_") and n not in
                 ("MEMORY_OS_WHISPER_MODEL",)] + ["OPENAI_API_KEY"]:
        os.environ.pop(name, None)
    if case == "role-off":
        return
    for name in ("MEMORY_OS_TEXT_MODEL", "MEMORY_OS_SPEECH_TEXT_MODEL"):
        os.environ[name] = "controlled-text"
    for name in ("MEMORY_OS_TEXT_ENDPOINT", "MEMORY_OS_SPEECH_TEXT_ENDPOINT"):
        os.environ[name] = base_url
    other = sha256(b"another invented recording").hexdigest()
    os.environ["MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256"] = other if case == "unlisted" else digest


def run_case(root, source, case, args, caps, base_bytes):
    folder = root / case
    folder.mkdir(mode=0o700)
    with source.open("rb") as f:
        digest = file_digest(f, "sha256").hexdigest()
    provider, base_url = None, None
    saved_key = os.environ.get("OPENAI_API_KEY")
    try:
        if case == "unreachable":
            base_url = f"http://127.0.0.1:{closed_port()}/v1"
        elif case not in ("role-off", "unlisted"):
            provider, base_url = start_provider(args, case, folder, caps)
        elif case == "unlisted":
            provider, base_url = start_provider(args, "unavailable", folder, caps)  # must receive nothing
        inbox = folder / "inbox"
        inbox.mkdir()
        configure(case, digest, base_url)
        host = Host(folder, "host")
        with host.run():
            host.ready()
            host.watch(inbox)
            place_source(source, inbox / ("placement" + source.suffix))
            result = await_result(host, digest)
            note, states = export(host, source, digest, folder, "final", result)
            traces = host.traces()
            item_id = host.item(digest)["item_id"]
        calls = provider_calls(folder)
    finally:
        if provider:
            provider.terminate()
            provider.wait(timeout=10)
        if saved_key is not None:
            os.environ["OPENAI_API_KEY"] = saved_key
    state, reason = states["describe"]
    want_state, want_reasons = EXPECT[case]
    markdown = note["markdown"].encode()
    parsed = reader.read_speech_note(markdown)
    events = [t for t in traces if t.get("block") in (SKIP_EVENT, FAIL_EVENT)
              and t.get("item_id") == item_id]
    verdicts = {
        "describe_state": [state, want_state, state == want_state],
        "reason": [reason, sorted(want_reasons), reason in want_reasons],
        "base_kept_no_guide": [parsed["guide_version"] is None and not parsed["rows"]],
        "equal_to_first_base": [None if base_bytes is None else markdown == base_bytes],
        "one_terminal_event": [[t["block"] for t in events], len(events) == 1],
        "provider_calls": [len(calls), 0 if case == "unlisted" else ">=1"],
        "provider_actions": [sorted({c.get("action") for c in calls})],
    }
    published = case in ("duplicate-brief", "over-cap-overview-once")
    if published:
        # DEC-011 / SPEC-065: the guide is published (a duplicate pair keeps one row; a rejected answer is
        # absorbed by the retry), the host and the note reader accepted the note above, and no skip or
        # failure event was written for the item.
        del verdicts["base_kept_no_guide"]
        verdicts["guide_published"] = [parsed["guide_version"] is not None and bool(parsed["rows"])]
        del verdicts["one_terminal_event"]
        verdicts["no_terminal_event"] = [[t["block"] for t in events], len(events) == 0]
    kept = verdicts["guide_published" if published else "base_kept_no_guide"][0]
    ok = (verdicts["describe_state"][2] and verdicts["reason"][2] and kept
          and verdicts["no_terminal_event" if published else "one_terminal_event"][1]
          and (verdicts["equal_to_first_base"][0] is not False
               or case in ("duplicate-brief", "over-cap-overview-once"))
          and (len(calls) == 0 if case == "unlisted" else True)
          and (len(calls) > 0 if case in ("unavailable", "over-cap-overview", "over-cap-chapters",
                                          "review-over-cap", "duplicate-brief", "over-cap-overview-once") else True))
    if case in ("over-cap-overview", "over-cap-chapters", "review-over-cap", "duplicate-brief",
                "over-cap-overview-once"):
        tampered = [c for c in calls if c.get("action", "unchanged") not in ("unchanged", "passthrough")]
        many = case == "duplicate-brief"  # one tampered answer per review request
        want = OVER_CAP.get(case, 1)      # SPEC-065: exactly 2 when tampered twice, exactly 1 when once
        verdicts["provider_tampered"] = [[c["action"] for c in tampered], want,
                                         len(tampered) >= 1 if many else len(tampered) == want]
        ok = ok and (len(tampered) >= 1 if many else len(tampered) == want)
    if case in OVER_CAP:
        # Trace: the rejection of the first answer (attempt 1), and of its retry (attempt 2) when tampered twice.
        # Only the tampered ("shape") rejections count: the real upstream may reject another request naturally.
        rejected = [(t.get("check"), t.get("attempt")) for t in traces
                    if t.get("block") == "TEXT_SYNTHESIS_REJECTED" and t.get("item_id") == item_id
                    and t.get("check") == "shape"]
        wanted = [("shape", attempt) for attempt in range(1, OVER_CAP[case] + 1)]
        verdicts["synthesis_rejections"] = [rejected, wanted, rejected == wanted]
        ok = ok and rejected == wanted
    print(json.dumps({"case": case, "verdict": "pass" if ok else "fail", **verdicts}, ensure_ascii=False), flush=True)
    return ok, markdown, parsed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("--upstream")
    parser.add_argument("--upstream-model")
    parser.add_argument("--only", nargs="+", choices=CASES, default=CASES)
    args = parser.parse_args(argv)
    os.umask(0o077)
    root, source = args.root.resolve(), args.source.resolve(strict=True)
    root.mkdir(mode=0o700)
    needs_upstream = {"over-cap-overview", "over-cap-chapters", "review-over-cap", "duplicate-brief",
                      "over-cap-overview-once"} & set(args.only)
    if needs_upstream and not args.upstream:
        parser.error("the tampering cases forward to --upstream")
    base_bytes, caps, passed = None, (4, 6), True
    for case in [c for c in CASES if c in args.only]:
        ok, markdown, parsed = run_case(root, source, case, args, caps, base_bytes)
        passed &= ok
        if base_bytes is None:
            base_bytes = markdown
            caps = reader.caps(parsed["transcript_bytes"])
            print(json.dumps({"caps": {"brief": caps[0], "contents": caps[1]},
                              "transcript_bytes": parsed["transcript_bytes"]}))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
