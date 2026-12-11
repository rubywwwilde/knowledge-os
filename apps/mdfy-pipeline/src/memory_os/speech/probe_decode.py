"""Read seekable, descriptor-only FFmpeg input and verify the timed PCM framing."""

from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import re
import select
import shutil
import signal
import subprocess
import sys
import time

RATE = 16_000
MAX_DURATION = 120 * 60
MAX_STREAMS = 64
MAX_SOURCE = 2 * 1024**3
DEMUXERS = "ogg,wav,mp3,mov,aac,flac,matroska,webm"
FRAME = re.compile(rb"n:\s*(\d+)\s+pts:\s*(-?\d+)\s+pts_time:\S+.*?nb_samples:(\d+)\b")
# Tool output is private. Pick only recognized events and numbers.
PROBE_LIMIT = 64 * 1024
FRAME_LIMIT = 16_384
JITTER = Fraction(1, RATE)


class MediaFailure(Exception):
    def __init__(self, reason: str, stage: str, diagnostic: str, check: str | None = None):
        super().__init__(reason)
        self.reason = reason
        self.stage = stage
        self.diagnostic = diagnostic
        self.check = check      # which test of the diagnostic failed (SPEC-010 amendment 3); None for most failures


@dataclass(frozen=True)
class Clock:
    end: float
    cancelled: object = None

    def remaining(self) -> float:
        remaining = self.end - time.monotonic()
        if remaining <= 0 or (self.cancelled and self.cancelled()):
            raise MediaFailure("media_timeout", "process", "deadline")
        return remaining


def child_env():
    # In particular, no provider credentials, proxy or dynamic loader settings.
    return {"PATH": os.defpath, "LC_ALL": "C", "PYTHONDONTWRITEBYTECODE": "1"}


@contextmanager
def process(command, stage, *, stdin=subprocess.PIPE, pass_fds=(), stderr=subprocess.DEVNULL):
    try:
        proc = subprocess.Popen(
            command, stdin=stdin, stdout=subprocess.PIPE, stderr=stderr,
            env=child_env(), start_new_session=True, pass_fds=pass_fds,
        )
    except OSError as error:
        raise MediaFailure("media_dependency_unavailable", stage, "process_start") from error
    try:
        yield proc
    finally:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        proc.wait()
        for f in (proc.stdin, proc.stdout, proc.stderr):
            if f is not None:
                f.close()


def wait(proc, clock):
    while proc.poll() is None:
        try:
            return proc.wait(timeout=min(.2, clock.remaining()))
        except subprocess.TimeoutExpired:
            continue
    return proc.returncode


class Pipe:
    def __init__(self, f, clock):
        self.fd = f.fileno()
        self.clock = clock
        self.buffer = bytearray()

    def read(self, size):
        while not select.select([self.fd], [], [], min(.2, self.clock.remaining()))[0]:
            pass
        return os.read(self.fd, size)

    def exact(self, size):
        if size > FRAME_LIMIT * 2:
            raise MediaFailure("media_timeline_invalid", "decode", "frame_size")
        data = bytearray()
        while len(data) < size:
            chunk = self.read(size - len(data))
            if not chunk:
                raise MediaFailure("media_decode_failed", "decode", "short_pcm")
            data.extend(chunk)
        return data

    def lines(self):
        while True:
            if (index := self.buffer.find(b"\n")) >= 0:
                line = bytes(self.buffer[:index])
                del self.buffer[:index + 1]
                yield line
                continue
            chunk = self.read(8192)
            if not chunk:
                return
            self.buffer.extend(chunk)
            if len(self.buffer) > PROBE_LIMIT:
                raise MediaFailure("media_decode_failed", "decode", "diagnostic_bound")


def tool_prefix():
    ffprobe, ffmpeg = (shutil.which(name) for name in ("ffprobe", "ffmpeg"))
    if not ffprobe or not ffmpeg:
        raise MediaFailure("media_dependency_unavailable", "probe", "tool_missing")
    return str(Path(ffprobe).resolve()), str(Path(ffmpeg).resolve())


def guarded(command):
    return [sys.executable, "-B", "-m", "memory_os.speech.child", "guard", str(os.getpid()), *command]


def capture(command, source, clock):
    source.seek(0)
    with process(guarded(command), "probe", stdin=source, stderr=subprocess.STDOUT) as proc:
        pipe = Pipe(proc.stdout, clock)
        data = bytearray()
        while chunk := pipe.read(8192):
            data.extend(chunk)
            if len(data) > PROBE_LIMIT:
                raise MediaFailure("media_limit", "probe", "probe_output")
        code = wait(proc, clock)
    return code, data


def seconds(value):
    if not isinstance(value, str) or not re.fullmatch(r"-?\d{1,12}(?:\.\d{1,9})?", value):
        return None
    return Fraction(value)


@dataclass(frozen=True)
class Probe:
    media_kind: str
    container: str
    stream: int
    origin: Fraction
    origin_kind: str
    duration: Fraction | None
    stream_count: int
    versions: tuple[str, str]


def _opus_zero_origin(source, binary, clock, stream, origin):
    """Confirm a Matroska codec-delay start estimate against the first real packet.

    FFmpeg may report the second packet as the format start while its decoder
    already emits the first audible frame at zero after applying Opus pre-skip.
    Inspect that packet on the same descriptor. Keep all decoded samples.
    """
    if stream.get("codec_name") != "opus" or seconds(stream.get("start_time")) != origin:
        return False
    try:
        delay = Fraction(int(stream["initial_padding"]), int(stream["sample_rate"]))
        tick = Fraction(stream["time_base"])
    except (KeyError, ValueError, TypeError, ZeroDivisionError):
        return False
    if not (0 < delay < 1 and 0 < tick <= Fraction(1, 100) and abs(origin-2*delay) <= tick):
        return False
    code, data = capture([
        binary, "-v", "error", "-protocol_whitelist", "fd", "-format_whitelist", DEMUXERS,
        "-max_streams", str(MAX_STREAMS), "-fd", "0", "-select_streams", str(stream["index"]),
        "-read_intervals", "%+#1", "-show_packets", "-show_entries",
        "packet=pts_time:packet_side_data=side_data_type,skip_samples", "-of", "json", "fd:",
    ], source, clock)
    if code:
        return False
    try:
        packet = json.loads(data)["packets"][0]
        pts = seconds(packet.get("pts_time"))
        return (pts is not None and pts < 0 and abs(pts + delay) <= tick
                and any(side.get("side_data_type") == "Skip Samples"
                        and side.get("skip_samples") == stream["initial_padding"]
                        for side in packet.get("side_data_list", [])))
    except (KeyError, ValueError, TypeError, AttributeError, IndexError):
        return False


def probe(source, tools, clock):
    versions = []
    for name, binary in zip(("ffprobe", "ffmpeg"), tools):
        code, out = capture([binary, "-hide_banner", "-version"], source, clock)
        version = re.match(name.encode() + rb" version ([A-Za-z0-9._+-]{1,80})", out)
        if code or not version:
            raise MediaFailure("media_dependency_unavailable", "probe", "tool_version")
        versions.append(version[1].decode("ascii"))
    # 'fd:' receives exactly one seekable input through stdin. Protocol 'file'
    # is absent (including for opens requested by an allowed demuxer).
    # The only read-capable inherited data descriptor is stdin.
    code, out = capture([
        tools[0], "-v", "error", "-protocol_whitelist", "fd",
        "-format_whitelist", DEMUXERS, "-max_streams", str(MAX_STREAMS), "-fd", "0",
        "-show_entries", "format=format_name,start_time,duration:"
        "stream=index,codec_type,codec_name,initial_padding,sample_rate,time_base,start_time:stream_disposition=default,attached_pic",
        "-of", "json", "fd:",
    ], source, clock)
    if re.search(rb"Number of (?:tracks|streams) exceeds max_streams \(\d+\)", out):
        raise MediaFailure("media_limit", "probe", "stream_count")
    if code:
        if b"Protocol not found" in out or b"Option not found" in out:
            raise MediaFailure("media_dependency_unavailable", "probe", "isolation")
        if b"exceeds max_streams" in out:
            raise MediaFailure("media_limit", "probe", "stream_count")
        if b"not on whitelist" in out or b"Invalid data found" in out:
            raise MediaFailure("unsupported_media", "probe", "format")
        raise MediaFailure("media_probe_failed", "probe", "probe_exit")
    try:
        info = json.loads(out)
        streams, fmt = info["streams"], info["format"]
        container = fmt["format_name"].split(",")[0]
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise MediaFailure("media_probe_failed", "probe", "probe_contract") from error
    if container not in DEMUXERS.split(","):
        raise MediaFailure("unsupported_media", "probe", "format")
    if len(streams) > MAX_STREAMS:
        raise MediaFailure("media_limit", "probe", "stream_count")
    media = [s for s in streams if not s.get("disposition", {}).get("attached_pic")]
    audio = [
        s for s in media if s.get("codec_type") == "audio"
        and type(s.get("index")) is int and s["index"] >= 0
    ]
    if not audio:
        raise MediaFailure("no_audio_stream", "probe", "audio_missing")
    index = min(audio, key=lambda s: (not s.get("disposition", {}).get("default"), s["index"]))["index"]
    video = any(s.get("codec_type") == "video" for s in media)
    origin = seconds(fmt.get("start_time"))
    origin_kind = "format"
    if origin is None:
        starts = [start for s in media if (start := seconds(s.get("start_time"))) is not None]
        if starts:
            origin, origin_kind = min(starts), "stream"
        elif container in {"wav", "flac", "aac"} and not video:
            # Raw ADTS and the simple audio file formats have a sample-clock origin.
            origin, origin_kind = Fraction(0), "sample_clock"
        else:
            raise MediaFailure("media_timeline_invalid", "probe", "origin")
    if container == "matroska" and len(media) == 1 and origin > 0 and _opus_zero_origin(
            source, tools[0], clock, audio[0], origin):
        origin, origin_kind = Fraction(0), "opus_packet_clock"
    # Raw variable-bitrate ADTS has no duration header. libavformat estimates
    # from the bitrate; only verified decoded EOS is a clock for this family.
    duration = None if container == "aac" else seconds(fmt.get("duration"))
    if duration is not None and duration > MAX_DURATION:
        raise MediaFailure("media_limit", "probe", "duration")
    if duration is not None and duration <= 0:
        duration = None
    return Probe("video" if video else "audio", container, index, origin, origin_kind,
                 duration, len(streams), tuple(versions))


@dataclass
class Decode:
    probe: Probe
    samples: int = 0
    gaps: Fraction = Fraction(0)
    end: Fraction = Fraction(0)
    duration: Fraction | None = None

    def blocks(self, source, ffmpeg, clock):
        source.seek(0)
        cmd = guarded([
            ffmpeg, "-nostdin", "-hide_banner", "-nostats", "-v", "info",
            "-xerror", "-copyts", "-protocol_whitelist", "fd",
            "-format_whitelist", DEMUXERS, "-max_streams", str(MAX_STREAMS), "-fd", "0", "-i", "fd:",
            "-map", f"0:{self.probe.stream}", "-vn", "-sn", "-dn",
            "-af", "aformat=sample_fmts=s16:sample_rates=16000:channel_layouts=mono,"
            "asettb=1/16000,ashowinfo", "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1",
        ])
        with process(cmd, "decode", stdin=source, stderr=subprocess.PIPE) as proc:
            pcm = Pipe(proc.stdout, clock)
            frame_no = 0
            for line in Pipe(proc.stderr, clock).lines():
                if b"ashowinfo" not in line or b"nb_samples:" not in line:
                    continue
                match = FRAME.search(line)
                if not match:
                    raise MediaFailure("media_timeline_invalid", "decode", "missing_pts")
                ordinal, pts, count = map(int, match.groups())
                if ordinal != frame_no or count < 1:
                    raise MediaFailure("media_timeline_invalid", "decode", "frame_order")
                frame_no += 1
                start = Fraction(pts, RATE) - self.probe.origin
                if abs(start - self.end) <= JITTER:
                    start = self.end
                if start < self.end:
                    raise MediaFailure("media_timeline_invalid", "decode", "backward_pts")
                end = start + Fraction(count, RATE)
                if end > MAX_DURATION or self.samples + count > RATE * MAX_DURATION:
                    raise MediaFailure("media_limit", "decode", "sample_extent")
                if self.probe.duration is not None and end - self.probe.duration > Fraction(1, 20):
                    raise MediaFailure("media_timeline_invalid", "decode", "declared_extent")
                data = pcm.exact(count * 2)
                self.gaps += start - self.end
                self.end, self.samples = end, self.samples + count
                yield start, data
                del data
            if pcm.read(1) or wait(proc, clock) or not self.samples:
                raise MediaFailure("media_decode_failed", "decode", "decode_exit")
        if self.probe.duration is None and self.probe.media_kind == "video":
            raise MediaFailure("media_timeline_invalid", "decode", "duration_missing")
        self.duration = max(self.end, self.probe.duration or Fraction(0))

    def duration_ms(self):
        return math.ceil(self.duration * 1000)
