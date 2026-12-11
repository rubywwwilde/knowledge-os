"""Coordinate local recognition, verified restart and bounded transcript assembly."""

from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
from importlib.metadata import version
import json
import os
import stat
import time

from .probe_decode import Clock, Decode, MAX_SOURCE, MediaFailure, RATE, probe, tool_prefix
from .recognizer import COUNTS, MODEL_SHA256, WHISPER_VERSION, check_model, identity, start_recognition, use_gpu
from .windows import (
    CONTEXT, CORE, FRAME, FLOOR_COUNTS, MAX_WINDOWS, ORDER_COUNTS, Partition, View, above_floor, active_span, cut_seam,
    ms, order_view, overlaps, reconcile, reconcile_bridge, stamp, voice_frames,
)

MAX_SEGMENTS = 10_000
MAX_TEXT_BYTES = 16 * 1024**2
SEAM_CONTEXT = 7 * RATE


@dataclass(frozen=True)
class MediaInfo:
    media_kind: str
    container: str
    audio_stream: int
    duration_ms: int
    seam_cuts: tuple = ()      # the cut seams, in milliseconds (SPEC-010 amendment 1)


@dataclass(frozen=True)
class SpeechSegment:
    start_ms: int
    end_ms: int
    text: str


class InvalidPrefix(Exception):
    pass


def canonical_hash(payload):
    return sha256(json.dumps(payload, ensure_ascii=True, separators=(",", ":"),
                             sort_keys=True).encode("ascii")).hexdigest()


def make_row(window, recipe, segments, seam_cut=False):
    row = {
        "core": window.number, "start": str(window.start), "end": str(window.end),
        "pcm_sha256": window.digest, "recipe": recipe,
        "segments": [[str(a), str(b), text] for a, b, text in segments],
    }
    if seam_cut:
        row["seam_cut"] = True
    row["row_sha256"] = canonical_hash(row)
    return row


def stored_segments(row, window, recipe):
    try:
        raw = row["segments"]
        if type(raw) is not list or len(raw) > MAX_SEGMENTS:
            raise ValueError
        result = []
        limit = window.end + Fraction(CORE + CONTEXT, RATE)
        for a, b, text in raw:
            if (type(a) is not str or type(b) is not str or len(a) > 50 or len(b) > 50
                    or type(text) is not str or not text or " ".join(text.split()) != text
                    or any(ord(c) < 32 or ord(c) == 127 for c in text)):
                raise ValueError
            start, end = Fraction(a), Fraction(b)
            if not window.pcm or not (window.start <= start < window.end and start < end <= limit):
                raise ValueError
            result.append((start, end, text))
        if row != make_row(window, recipe, result, seam_cut=row.get("seam_cut") is True):
            raise ValueError
        return result
    except (AttributeError, KeyError, TypeError, ValueError, ZeroDivisionError) as error:
        raise InvalidPrefix("checkpoint_row") from error


class Accumulator:
    def __init__(self):
        self.segments = []
        self.end = Fraction(0)
        self.nbytes = 0

    def add(self, segments, *, from_prefix=False):
        for start, end, text in segments:
            # The last guard on what the seam code publishes. `check` names which test failed (SPEC-010 amendment 3).
            if start < self.end or ms(start) >= ms(end):
                if from_prefix:
                    raise InvalidPrefix("checkpoint_segments")
                raise MediaFailure("media_recognition_failed", "assembly", "segment_order",
                                   "overlap" if start < self.end else "zero_ms")
            try:
                self.nbytes += len(text.encode("utf-8")) + bool(self.segments)
            except UnicodeEncodeError as error:
                if from_prefix:
                    raise InvalidPrefix("checkpoint_text") from error
                raise MediaFailure("media_recognition_failed", "assembly", "segment_text") from error
            if self.nbytes > MAX_TEXT_BYTES or len(self.segments) >= MAX_SEGMENTS:
                if from_prefix:
                    raise InvalidPrefix("checkpoint_limit")
                raise MediaFailure("media_limit", "assembly", "transcript_count")
            self.segments.append(SpeechSegment(ms(start), ms(end), text))
            self.end = end


@contextmanager
def verified_source(path, digest, clock, trace):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError as error:
        raise MediaFailure("source_missing", "source", "source_open") from error
    except OSError as error:
        raise MediaFailure("source_unreadable", "source", "source_open") from error
    with os.fdopen(fd, "rb") as file:
        try:
            opened = os.fstat(fd)
            if not stat.S_ISREG(opened.st_mode):
                raise MediaFailure("source_changed", "source", "source_type")
            if opened.st_size > MAX_SOURCE:
                raise MediaFailure("media_limit", "source", "source_size")
            trace(8, "MEDIA_SOURCE_OPENED", size_bytes=opened.st_size)
            snapshot = identity(opened)
            hashed = sha256()
            count = 0
            while data := file.read(1024 * 1024):
                clock.remaining()
                count += len(data)
                if count > opened.st_size:
                    raise MediaFailure("source_changed", "source", "source_size_changed")
                hashed.update(data)
            if hashed.hexdigest() != digest or count != opened.st_size:
                raise MediaFailure("source_changed", "source", "source_digest")
            if snapshot != identity(os.fstat(fd)) or snapshot != identity(os.lstat(path)):
                raise MediaFailure("source_changed", "source", "source_identity")
            trace(9, "MEDIA_SOURCE_VERIFIED", size_bytes=count)
            yield file
            clock.remaining()
            if snapshot != identity(os.fstat(fd)) or snapshot != identity(os.lstat(path)):
                raise MediaFailure("source_changed", "source", "source_identity")
        except FileNotFoundError as error:
            raise MediaFailure("source_missing", "source", "source_identity") from error
        except OSError as error:
            raise MediaFailure("source_unreadable", "source", "source_io") from error


def observe(view, window, segments, trace, *, recovered=False, suppressed=0):
    trace(9, "SPEECH_CORE_READY", core=window.number, start_ms=ms(window.start),
          end_ms=ms(window.end), start_us=ms(window.start * 1000), end_us=ms(window.end * 1000),
          context_start_ms=ms(view.bounds[0]), context_end_ms=ms(view.bounds[1]),
          voiced=bool(window.voiced), recovered=recovered, segments=len(segments), suppressed=suppressed)


def tally(counts, result):
    """Add what the reply rule did to one reply. A reply without its counts is a defect: fail loudly."""
    for key in COUNTS:
        counts[key] += result.counts[key]


def recognize(window, get_child, counts):
    bounds = active_span(window)
    if bounds is None:
        counts["silent_cores"] += 1
        return View(window.start, window.end, (window.start, window.end), [])
    a, b = bounds
    offset, stop = (int((t - window.origin) * RATE) for t in bounds)
    counts["recognition_calls"] += 1
    with window.pcm[2 * offset:2 * stop] as pcm:
        counts["max_asr_input_bytes"] = max(counts["max_asr_input_bytes"], len(pcm))
        result = get_child().recognize(pcm, a)
    tally(counts, result)
    valid = [
        segment for segment in result
        if any(overlaps(segment, region) for region in window.voiced)
    ]
    counts["vad_suppressed"] += len(result) - len(valid)
    return View(window.start, window.end, (a, b), order_view(valid, counts))


def left_seam_pcm(window):
    stop = int((window.end - window.origin) * RATE)
    first = max(0, stop - SEAM_CONTEXT)
    return stamp(window.origin, first), bytes(window.pcm[2 * first:2 * stop])


def bridge_view(window, left_pcm, get_child, counts):
    start, leading = left_pcm
    if not leading or not window.pcm or start + Fraction(len(leading), 2 * RATE) != window.start:
        raise MediaFailure("media_recognition_failed", "windows", "seam_geometry")
    first = int((window.start - window.origin) * RATE)
    with window.pcm[2 * first:2 * (first + SEAM_CONTEXT)] as trailing:
        pcm = leading + trailing
    bounds = start, start + Fraction(len(pcm), 2 * RATE)
    counts["recognition_calls"] += 1
    counts["max_asr_input_bytes"] = max(counts["max_asr_input_bytes"], len(pcm))
    samples = len(pcm) // 2
    voiced = tuple((stamp(start, frame), stamp(start, min(frame + FRAME, samples)))
                   for frame in voice_frames(pcm))
    result = get_child().recognize(pcm, start)
    tally(counts, result)
    segments = [s for s in result if any(overlaps(s, region) for region in voiced)]
    counts["vad_suppressed"] += len(result) - len(segments)
    return View(window.start, window.end, bounds, order_view(segments, counts), voiced=voiced)


def run(source, parsed, ffmpeg, clock, model, gpu, recipe, checkpoints, prefix, trace):
    if type(prefix) is not list or len(prefix) > MAX_WINDOWS:
        raise InvalidPrefix("checkpoint_count")
    decoded = Decode(parsed)
    partition = Partition()
    result = Accumulator()
    counts = {"silent_cores": 0, "recognition_calls": 0, "vad_suppressed": 0,
              "max_asr_input_bytes": 0, "seam_rereads": 0, "seam_cuts": 0, **dict.fromkeys(COUNTS, 0),
              **dict.fromkeys(ORDER_COUNTS, 0), **dict.fromkeys(FLOOR_COUNTS, 0)}
    child = None
    pending = None
    last_window = None
    seam_pcm = None
    peak_seam_bytes = 0
    resume_fresh = None
    resume_cut = False
    restore_floor = Fraction(0)
    cuts = []
    unchecked_crossings = []
    started = time.monotonic()

    with ExitStack() as exits:
        def get_child():
            nonlocal child
            if child is None:
                child = exits.enter_context(start_recognition(model, clock, gpu))
                trace(8, "SPEECH_MODEL_LOADED", model_sha256=MODEL_SHA256, binding=WHISPER_VERSION)
            return child

        blocks = exits.enter_context(closing(decoded.blocks(source, ffmpeg, clock)))
        windows = exits.enter_context(closing(partition.windows(blocks, decoded)))

        def commit(view, window, segments, suppressed=0, cut=False, right=None):
            # Step F (SPEC-010 amendment 4): nothing is published before the previous core's end. A segment moved to
            # the core's end or later belongs to the next core, and goes into its view. With no next core, it is dropped.
            segments, handed = above_floor(segments, result.end, window.end, counts, final=right is None)
            if handed:
                right.segments = sorted([*right.segments, *handed], key=lambda s: (s[0], s[1]))
            result.add(segments)
            observe(view, window, segments, trace, suppressed=suppressed)
            if checkpoints is not None:
                checkpoints.commit(make_row(window, recipe, segments, cut))
                trace(8, "SPEECH_CHECKPOINT_COMMITTED", core=window.number, segments=len(segments))

        def resolve(left, right, window, recovered=False):
            """Resolve one seam: `(owned, suppressed, cut)`, `cut` being None unless the seam was cut by time."""
            nonlocal peak_seam_bytes
            try:
                return (*reconcile(left, right), None)
            except MediaFailure:
                leading_bytes = len(seam_pcm[1])
                peak_seam_bytes = max(peak_seam_bytes, 2 * leading_bytes + 2 * SEAM_CONTEXT)
                bridge = bridge_view(window, seam_pcm, get_child, counts)
                counts["seam_rereads"] += 1
                trace(9, "SPEECH_SEAM_REREAD", core=last_window.number,
                      start_ms=ms(bridge.bounds[0]), end_ms=ms(bridge.bounds[1]),
                      segments=len(bridge.segments))
                try:
                    return (*reconcile_bridge(left, right, bridge), None)
                except MediaFailure as error:
                    # Only a seam that the views and the independent re-read both failed to reconcile is cut.
                    if (str(error), error.stage, error.diagnostic) != (
                            "media_recognition_failed", "windows", "seam_conflict"):
                        raise
                cut = cut_seam(left, right)
                trace(9, "SPEECH_SEAM_CUT", core=last_window.number, end_ms=ms(left.end),
                      segments=len(cut.owned), cut_split=cut.split, cut_kept_whole=cut.whole,
                      suppressed=cut.suppressed, suppressed_ms=cut.suppressed_ms,
                      repeated_ms=cut.repeated_ms, recovered=recovered)
                return cut.owned, cut.suppressed, cut

        def retain_seam(window):
            nonlocal peak_seam_bytes, seam_pcm
            current = left_seam_pcm(window)
            previous_bytes = len(seam_pcm[1]) if seam_pcm is not None else 0
            peak_seam_bytes = max(peak_seam_bytes, previous_bytes + len(current[1]))
            seam_pcm = current

        for window in windows:
            clock.remaining()
            pcm_end = window.origin + Fraction(len(window.pcm), 2 * RATE)
            if unchecked_crossings:
                if not window.pcm or any(
                        start < window.origin or end > pcm_end
                        for start, end in unchecked_crossings):
                    raise InvalidPrefix("checkpoint_context")
                unchecked_crossings = []
            if window.number < len(prefix):
                saved = stored_segments(prefix[window.number], window, recipe)
                seam_cut = prefix[window.number].get("seam_cut") is True
                if seam_cut:
                    if decoded.duration is not None and window.end == decoded.duration:
                        raise InvalidPrefix("checkpoint_row")      # the last core has no right seam
                    cuts.append(ms(window.end))
                restore_floor = result.end          # the floor core `window.number` was committed at
                result.add(saved, from_prefix=True)
                unchecked_crossings = [(a, b) for a, b, _ in saved if b > pcm_end]
                bounds = (window.origin, pcm_end)
                durable = View(window.start, window.end, bounds, saved, durable=True)
                observe(durable, window, saved, trace, recovered=True)
                if window.number + 1 == len(prefix):
                    trace(9, "SPEECH_CHECKPOINT_RESTORED", cores=len(prefix),
                          segments=len(result.segments), end_ms=ms(window.end), seam_cuts=len(cuts))
                    if window.end != decoded.duration:
                        # Recompute precisely the resume view. The committed
                        # interpretation remains authoritative at its right seam.
                        previous_calls = counts["recognition_calls"]
                        resume_fresh = recognize(window, get_child, counts)
                        trace(9, "SPEECH_RESUME_CONTEXT", core=window.number,
                              start_ms=ms(window.start), end_ms=ms(window.end),
                              recognition_calls=counts["recognition_calls"] - previous_calls)
                        pending = durable
                        resume_cut = seam_cut
                        retain_seam(window)
                last_window = window
                continue
            view = recognize(window, get_child, counts)
            if pending is not None:
                if pending.durable:
                    try:
                        owned, _, cut = resolve(resume_fresh, view, window, recovered=True)
                    except MediaFailure as error:
                        raise InvalidPrefix("checkpoint_seam") from error
                    if (cut is not None) != resume_cut:
                        raise InvalidPrefix("checkpoint_seam")
                    # Core k's row was committed after step F: apply it to the recomputed segments, at the floor
                    # recorded when the row was restored. The counts of this repeat are not added.
                    owned, handed = above_floor(owned, restore_floor, pending.end,
                                                dict.fromkeys((*FLOOR_COUNTS, "alignments_dropped"), 0))
                    if handed:
                        view.segments = sorted([*view.segments, *handed], key=lambda s: (s[0], s[1]))
                    # The prior (left) join is already durable and may have
                    # changed earlier portions of the recomputed view.
                    comparable_start = max(pending.start + Fraction(2 * CONTEXT, RATE),
                                           pending.end - Fraction(SEAM_CONTEXT, RATE))
                    if ([s for s in owned if s[0] >= comparable_start or s[1] > pending.end] !=
                            [s for s in pending.segments if s[0] >= comparable_start or s[1] > pending.end]
                            or any(s[0] < result.end for s in view.segments if s[0] >= window.start)):
                        raise InvalidPrefix("checkpoint_seam")
                else:
                    owned, suppressed, cut = resolve(pending, view, window)
                    if cut is not None:
                        cuts.append(ms(last_window.end))
                    commit(pending, last_window, owned, suppressed, cut is not None, view)
            pending, last_window = view, window
            retain_seam(window)

        if unchecked_crossings or partition.core_count < len(prefix):
            raise InvalidPrefix("checkpoint_extent")
        if pending is not None and not pending.durable:
            owned = [s for s in pending.segments if pending.start <= s[0] < pending.end]
            commit(pending, last_window, owned)
    if decoded.duration is None or partition.cursor != decoded.duration or result.end > decoded.duration:
        raise MediaFailure("media_timeline_invalid", "assembly", "duration_coverage")
    trace(8, "MEDIA_DECODE_COMPLETED", duration_ms=decoded.duration_ms(),
          samples=decoded.samples, gap_ms=ms(decoded.gaps),
          tail_ms=ms(decoded.duration - decoded.end),
          pcm_buffer_bytes=partition.peak_pcm_bytes + peak_seam_bytes,
          elapsed_ms=round((time.monotonic() - started) * 1000))
    counts["seam_cuts"] = len(cuts)
    trace(9, "SPEECH_RECOGNITION_COMPLETED", cores=partition.core_count,
          segments=len(result.segments), transcript_bytes=result.nbytes, **counts)
    if not result.segments:
        raise MediaFailure("no_speech", "recognizer", "no_segments" if counts["recognition_calls"]
                           else "vad_silence")
    return MediaInfo(parsed.media_kind, parsed.container, parsed.stream, decoded.duration_ms(), tuple(cuts)), result.segments


def transcribe(source_path, digest, checkpoints, trace, *, deadline=None, cancelled=None):
    """Transcribe a verified host source through an optional epoch-fenced staging adapter."""
    clock = Clock(time.monotonic() + 1200 if deadline is None else deadline, cancelled)
    model = check_model(clock)
    gpu = use_gpu()
    tools = tool_prefix()
    with verified_source(source_path, digest, clock, trace) as source:
        parsed = probe(source, tools, clock)
        trace(9, "MEDIA_STREAM_SELECTED", stream=parsed.stream, streams=parsed.stream_count,
              container=parsed.container, media_kind=parsed.media_kind, origin=parsed.origin_kind,
              duration_ms=None if parsed.duration is None else ms(parsed.duration),
              ffprobe_version=parsed.versions[0], ffmpeg_version=parsed.versions[1])
        recipe = canonical_hash({
            "adapter": "timed-ffmpeg-ashowinfo-v1", "window": "continuous-vad-dtw-seam-v6",
            "tools": parsed.versions, "stream": parsed.stream, "origin": str(parsed.origin),
            "source": digest, "binding": WHISPER_VERSION, "weights": MODEL_SHA256,
            "vad": version("webrtcvad-wheels"), "gpu": gpu,
        })
        trace(9, "SPEECH_MODEL_VERIFIED", model_sha256=MODEL_SHA256, binding=WHISPER_VERSION)
        prefix = checkpoints.load() if checkpoints is not None else []
        try:
            return run(source, parsed, tools[1], clock, model, gpu, recipe, checkpoints, prefix, trace)
        except InvalidPrefix as error:
            if checkpoints is None:
                raise
            checkpoints.invalidate()
            trace(9, "SPEECH_CHECKPOINT_INVALIDATED", reason=str(error))
            return run(source, parsed, tools[1], clock, model, gpu, recipe, checkpoints, [], trace)
