"""SPEC-328: the worker reads the verified descriptor and reaches a clip by a seek where the seek is exact.

Invented sound only (ffmpeg's own generators). The reference is the pipeline's own decoding from the first byte, which is the clock of the
transcript."""

from base64 import b64decode
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import wave
from io import BytesIO

import pytest

from memory_os import citation

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
SCRIPT = str(Path(citation.__file__))
# A tone that changes every second: the clip's second can be heard from its samples.
TONE = "aevalsrc=0.5*sin(2*PI*(300+40*floor(t))*t):s=16000:d={d}"
# Noise from a fixed seed: unlike a tone, it has one alignment only, so the shift of a lossy clip can be measured.
NOISE = "anoisesrc=r=16000:seed=7:a=0.4:d={d}"


def encode(path, args, seconds, extra_input=None, source=NOISE):
    command = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", source.format(d=seconds)]
    if extra_input:
        command += ["-f", "lavfi", "-i", extra_input.format(d=seconds)]
    subprocess.run(command + args + [str(path)], check=True)
    return path


def reference(path, stream=None):
    """The whole file decoded from its first byte, at 16 kHz mono: the clock the transcript's times are counted on."""
    track = ["-map", f"0:{stream}"] if stream is not None else []
    pcm = subprocess.check_output(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), *track, "-vn", "-ac", "1", "-ar", "16000",
                                   "-f", "s16le", "pipe:1"])
    return [int.from_bytes(pcm[i:i + 2], "little", signed=True) for i in range(0, len(pcm), 2)]


def from_the_start(path, stream, start_ms, ms):
    """What the worker gave before this change: `-ss` after the input, decoding from the first byte."""
    pcm = subprocess.check_output(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", f"0:{stream}", "-ss", str(start_ms / 1000),
                                   "-t", str(ms / 1000), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"])
    return [int.from_bytes(pcm[i:i + 2], "little", signed=True) for i in range(0, len(pcm), 2)]


def work(path, request, seconds=60):
    """Run the worker as the server does: the request on standard input, the file on descriptor 3."""
    body = {"kind": "media", "source": "", "claim": "", "segment": 1, **request}
    done = subprocess.run(["sh", "-c", 'exec "$0" -IB "$1" 3<"$2"', sys.executable, SCRIPT, str(path)],
                          input=json.dumps(body).encode() + b"\n", stdout=subprocess.PIPE, check=True, timeout=seconds)
    return json.loads(done.stdout)


def samples_of(clip):
    with wave.open(BytesIO(b64decode(clip["data"])), "rb") as wav:
        raw = wav.readframes(wav.getnframes())
    return [int.from_bytes(raw[i:i + 2], "little", signed=True) for i in range(0, len(raw), 2)]


def shift_of(clip, truth):
    """How many samples the clip lies from the reference (the same stretch decoded from the start): the shift of least difference within 40 ms."""
    got = samples_of(clip)[:2000]
    padded = [0] * 640 + truth + [0] * 640
    return min(range(-640, 641), key=lambda d: sum(abs(a - b) for a, b in zip(got, padded[640 + d:640 + d + 2000])))


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    d = tmp_path_factory.mktemp("media")
    files = {
        "wav": encode(d / "a.wav", ["-c:a", "pcm_s16le"], 40),
        "mp3": encode(d / "a.mp3", ["-c:a", "libmp3lame"], 40),
        "ogg": encode(d / "a.ogg", ["-c:a", "libopus"], 40),
        "webm": encode(d / "a.webm", ["-c:a", "libopus"], 40),
        "mkv_flac": encode(d / "f.mkv", ["-c:a", "flac"], 40),
        "mkv_ima": encode(d / "i.mkv", ["-c:a", "adpcm_ima_wav", "-ar", "22050"], 40),
        "mp4": encode(d / "a.mp4", ["-c:a", "aac"], 40),
        "mp4_trailing": encode(d / "t.mp4", ["-c:a", "aac"], 40),
        "ima_wav": encode(d / "i.wav", ["-c:a", "adpcm_ima_wav", "-ar", "22050"], 40),
        "ms_wav": encode(d / "m.wav", ["-c:a", "adpcm_ms", "-ar", "22050"], 40),
    }
    # A second track: speech-like tones in track 1, silence video track 0 with a late-starting audio of another pitch
    two = d / "two.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", NOISE.format(d=40), "-f", "lavfi", "-i",
                    "anoisesrc=r=16000:seed=9:a=0.4:d=40", "-map", "0:a", "-map", "1:a", "-c:a", "pcm_s16le", str(two)], check=True)
    files["two_tracks"] = two
    late = d / "late.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "color=c=black:s=64x64:r=5:d=40", "-itsoffset", "3",
                    "-f", "lavfi", "-i", NOISE.format(d=37), "-c:v", "mpeg4", "-c:a", "aac", "-shortest", str(late)], check=True)
    files["late_track"] = late
    return files


@pytest.mark.parametrize("name,stream", [("wav", 0), ("mp3", 0), ("ogg", 0), ("webm", 0), ("mp4", 0), ("mp4_trailing", 0),
                                         ("mkv_flac", 0), ("mkv_ima", 0), ("two_tracks", 1), ("late_track", 1)])
def test_a_clip_after_the_tenth_second_lies_within_a_millisecond_of_the_transcripts_clock_and_has_the_exact_samples(made, name, stream):
    path = made[name]
    start = 23_321
    clip = work(path, {"startMs": start, "endMs": start + 1_190, "audioStream": stream})
    assert clip["kind"] == "time" and clip["sampleCount"] == 1_190 * 16 and len(samples_of(clip)) == 1_190 * 16
    assert abs(shift_of(clip, from_the_start(path, stream, start, 1_190))) <= 16, name
    assert clip["clipMethod"] == "seek"


@pytest.mark.parametrize("name", ["ima_wav", "ms_wav"])
def test_a_wav_with_block_compression_is_decoded_from_the_start_and_is_exact(made, name):
    path = made[name]
    truth = reference(path, 0)
    clip = work(path, {"startMs": 30_000, "endMs": 31_000, "audioStream": 0})
    assert clip["clipMethod"] == "start" and samples_of(clip) == truth[30_000 * 16:31_000 * 16]


def test_a_start_within_the_first_ten_seconds_decodes_from_the_start_and_gives_todays_bytes(made):
    truth = reference(made["wav"], 0)
    clip = work(made["wav"], {"startMs": 4_000, "endMs": 5_000, "audioStream": 0})
    assert clip["clipMethod"] == "start" and samples_of(clip) == truth[4_000 * 16:5_000 * 16]


def test_a_tone_changed_every_second_is_heard_where_the_transcript_says(tmp_path):
    tone = encode(tmp_path / "tone.wav", ["-c:a", "pcm_s16le"], 40, source=TONE)
    clip = work(tone, {"startMs": 25_000, "endMs": 26_000, "audioStream": 0})
    assert samples_of(clip) == reference(tone, 0)[25_000 * 16:26_000 * 16]


def test_an_ogg_with_a_pause_of_forty_seconds_opens_where_the_transcripts_clock_puts_it(tmp_path):
    first = encode(tmp_path / "a.ogg", ["-c:a", "libopus"], 10)
    pause = tmp_path / "p.ogg"
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(first), "-af", "adelay=40000|40000", "-c:a", "libopus", str(pause)],
                   check=True)
    start = len(reference(pause, 0)) // 16 - 3_000
    clip = work(pause, {"startMs": start, "endMs": start + 1_000, "audioStream": 0})
    assert abs(shift_of(clip, from_the_start(pause, 0, start, 1_000))) <= 16


def test_a_start_past_the_end_of_the_file_is_refused_and_a_context_clip_stays_whole(made):
    assert work(made["wav"], {"startMs": 39_900, "endMs": 41_000, "audioStream": 0})["reason"] == "invalid_location"
    context = work(made["wav"], {"startMs": 20_000, "endMs": 20_500, "audioStream": 0, "context": True})
    assert (context["startMs"], context["endMs"]) == (19_000, 21_500)


def test_the_rule_for_a_wav_is_whole_numbers_and_a_missing_value_is_not_exact():
    # 16-bit PCM at 16 kHz: a packet of 2,048 bytes holds 1,024 samples at 256,000 bits per second
    assert citation.exact_rate(2048, 16000, 1024, 256000)
    assert not citation.exact_rate(2048, 16000, 1024, 256001)           # a rate that is one off
    assert not citation.exact_rate(2048, 16000, 1024, 0)
    for missing in range(4):
        values = [2048, 16000, 1024, 256000]
        values[missing] = None
        assert not citation.exact_rate(*values)
    assert not citation.exact_rate(2048, 22050, 4000, 352800 * 2)       # IMA's rounded rate in bytes


def test_a_pcm_header_with_a_wrong_rate_in_bytes_still_opens_the_exact_clip(tmp_path):
    path = encode(tmp_path / "w.wav", ["-c:a", "pcm_s16le"], 40)
    raw = bytearray(path.read_bytes())
    raw[28:32] = (123456).to_bytes(4, "little")             # the header's rate in bytes per second, wrong
    path.write_bytes(raw)
    clip = work(path, {"startMs": 20_000, "endMs": 21_000, "audioStream": 0})
    assert samples_of(clip) == reference(path, 0)[20_000 * 16:21_000 * 16]


# -- the worker's input and its end (test 4) ----------------------------------------------------------------------------------

def test_the_worker_reads_descriptor_3_stdin_ends_after_the_request_and_ffmpeg_gets_no_path(monkeypatch, tmp_path):
    seen = []
    real = subprocess.run

    def spy(args, **kwargs):
        seen.append((list(args), kwargs))
        return real(args, **kwargs)

    path = encode(tmp_path / "s.wav", ["-c:a", "pcm_s16le"], 30)
    fd = os.open(path, os.O_RDONLY)
    try:
        kept = os.dup(3)                  # whatever the test runner keeps on descriptor 3 is put back
    except OSError:
        kept = None
    os.dup2(fd, 3)
    monkeypatch.setattr(subprocess, "run", spy)
    try:
        clip = citation.audio(None, {"startMs": 20_000, "endMs": 21_000, "segment": 1, "audioStream": 0})
    finally:
        if kept is None:
            os.close(3)
        else:
            os.dup2(kept, 3)
            os.close(kept)
        os.close(fd)
    assert clip["kind"] == "time"
    assert seen, "ffmpeg did not run"
    for args, kwargs in seen:
        assert str(path) not in " ".join(args) and args[args.index("-protocol_whitelist") + 1] == "fd"
        assert args[args.index("-fd") + 1] == "3" and args[args.index("-i") + 1] == "fd:"
        assert kwargs["stdin"] == subprocess.DEVNULL and kwargs["pass_fds"] == (3,)


def test_no_temporary_file_is_made_and_standard_input_holds_only_the_request(tmp_path):
    path = encode(tmp_path / "s.wav", ["-c:a", "pcm_s16le"], 30)
    source = Path(citation.__file__).read_text()
    assert "tempfile" not in source and "TemporaryFile" not in source
    request = json.dumps({"kind": "media", "source": "", "claim": "", "segment": 1, "startMs": 15_000, "endMs": 16_000, "audioStream": 0})
    # Standard input is closed after the request line: the worker must not wait for more.
    done = subprocess.run(["sh", "-c", 'exec "$0" -IB "$1" 3<"$2"', sys.executable, SCRIPT, str(path)],
                          input=request.encode() + b"\n", stdout=subprocess.PIPE, check=True, timeout=20)
    assert json.loads(done.stdout)["kind"] == "time"


def test_sigterm_ends_the_worker_and_the_ffmpeg_it_started(tmp_path):
    """The server ends a cancelled or late worker with SIGTERM; ffmpeg must not outlive it (decoding from the start is the slow way)."""
    path = encode(tmp_path / "slow.wav", ["-c:a", "adpcm_ima_wav", "-ar", "22050"], 7000, source="anoisesrc=d={d}:r=22050")
    request = json.dumps({"kind": "media", "source": "", "claim": "", "segment": 1, "startMs": 6_900_000, "endMs": 6_901_000, "audioStream": 0})
    worker = subprocess.Popen(["sh", "-c", 'exec "$0" -IB "$1" 3<"$2"', sys.executable, SCRIPT, str(path)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE)
    worker.stdin.write(request.encode() + b"\n")
    worker.stdin.close()
    children = []
    for _ in range(100):
        children = subprocess.run(["pgrep", "-P", str(worker.pid), "ffmpeg"], stdout=subprocess.PIPE).stdout.split()
        if children:
            break
        time.sleep(0.02)
    worker.send_signal(signal.SIGTERM)
    worker.wait(timeout=5)
    time.sleep(1)
    alive = [pid for pid in children if subprocess.run(["kill", "-0", pid.decode()], stderr=subprocess.DEVNULL).returncode == 0]
    assert children and not alive


def test_sigterm_is_handled_only_around_ffmpeg():
    source = Path(citation.__file__).read_text()
    assert source.count("signal.signal(") == 2          # set before the call and restored after it, in `_ffmpeg` alone
    assert "def _ffmpeg" in source and source.index("signal.signal(") > source.index("def _ffmpeg")


def test_a_flac_in_matroska_after_a_seek_never_has_a_sample_too_many_or_too_few(tmp_path):
    """The Verifier's note: after a seek in Matroska the clip can be one sample short, and the exact count refused a place that opens today."""
    path = encode(tmp_path / "f44.mkv", ["-c:a", "flac", "-ar", "44100"], 40)
    for start in range(12_000, 38_000, 1_013):
        clip = work(path, {"startMs": start, "endMs": start + 300, "audioStream": 0})
        assert clip["kind"] == "time" and clip["sampleCount"] == 300 * 16, start


def test_a_container_that_is_not_named_decodes_from_the_start_and_every_tested_one_seeks(made, monkeypatch):
    monkeypatch.setattr(citation, "SEEK_CONTAINERS", set())
    fd = os.open(made["mp3"], os.O_RDONLY)
    try:
        kept = os.dup(3)
    except OSError:
        kept = None
    os.dup2(fd, 3)
    try:
        assert citation.seek_is_exact(0) is False
        monkeypatch.undo()
        assert citation.seek_is_exact(0) is True
    finally:
        if kept is None:
            os.close(3)
        else:
            os.dup2(kept, 3)
            os.close(kept)
        os.close(fd)
