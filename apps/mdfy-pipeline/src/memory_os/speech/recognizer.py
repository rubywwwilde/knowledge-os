"""Pinned local model verification and a bounded persistent native ASR child."""

from contextlib import contextmanager
from fractions import Fraction
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import select
import stat
import sys
import threading

from .probe_decode import MediaFailure, Pipe, RATE, process, wait
from .windows import AlignedSegment

MODEL_SHA256 = "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69"
MODEL_SIZE = 1_624_555_275
WHISPER_VERSION = "1.5.1"
VERIFIED = None
MODEL_LOCK = threading.Lock()


def identity(s):
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


# The weights and the accelerator flag of the effective configuration (SPEC-064), set at the service's start.
# None: nothing was configured through a models file or the loader, and the environment is read as before.
SETTINGS = None


def configure(settings):
    """`settings` is `(weights path or None, gpu flag)` from the effective configuration, or None."""
    global SETTINGS
    SETTINGS = settings


def weights_path():
    return os.environ.get("MEMORY_OS_WHISPER_MODEL") if SETTINGS is None else SETTINGS[0]


def use_gpu():
    return os.environ.get("MEMORY_OS_WHISPER_GPU") == "1" if SETTINGS is None else bool(SETTINGS[1])


def check_model(clock):
    global VERIFIED

    path = weights_path()
    if not path:
        raise MediaFailure("media_not_configured", "recognizer", "model_unset")
    try:
        if version("pywhispercpp") != WHISPER_VERSION:
            raise MediaFailure("media_dependency_unavailable", "recognizer", "binding_version")
        version("webrtcvad-wheels")
    except PackageNotFoundError as error:
        raise MediaFailure("media_dependency_unavailable", "recognizer", "binding_missing") from error
    if not Path(path).is_absolute():
        raise MediaFailure("media_dependency_unavailable", "recognizer", "model_path")
    with MODEL_LOCK:
        try:
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as model:
                opened = os.fstat(model.fileno())
                if not stat.S_ISREG(opened.st_mode) or opened.st_size != MODEL_SIZE:
                    raise MediaFailure("media_dependency_unavailable", "recognizer", "model_size")
                key = identity(opened)
                if VERIFIED != (path, key):
                    digest = hashlib.sha256()
                    while chunk := model.read(1024 * 1024):
                        clock.remaining()
                        digest.update(chunk)
                    if digest.hexdigest() != MODEL_SHA256:
                        raise MediaFailure("media_dependency_unavailable", "recognizer", "model_digest")
                if identity(os.stat(path)) != key or identity(os.fstat(model.fileno())) != key:
                    raise MediaFailure("media_dependency_unavailable", "recognizer", "model_identity")
                VERIFIED = path, key
        except OSError as error:
            raise MediaFailure("media_dependency_unavailable", "recognizer", "model_open") from error
    return path, key


COUNTS = ("clipped_ends", "dropped_after_end", "alignments_dropped",
          "degenerate_dropped", "dropped_before_start", "clipped_starts", "dropped_chars")


class Replies(list):
    """The segments of one reply, with how often the reply rule clipped, dropped or de-anchored."""

    def __init__(self):
        super().__init__()
        self.counts = dict.fromkeys(COUNTS, 0)


def shape_check(item):
    """The first failing test of a native segment's shape, or None: `item_type`, `item_arity`, `start_type`, `end_type`,
    `text_type`, `words_type`. `bool` is not `int`."""
    if not isinstance(item, list):
        return "item_type"
    if len(item) != 4:
        return "item_arity"
    if type(item[0]) is not int:
        return "start_type"
    if type(item[1]) is not int:
        return "end_type"
    if not isinstance(item[2], str):
        return "text_type"
    if not isinstance(item[3], list):
        return "words_type"
    return None


class Recognition:
    def __init__(self, proc, clock):
        self.proc = proc
        self.clock = clock
        self.output = Pipe(proc.stdout, clock).lines()

    def reply(self, reason="media_recognition_failed"):
        try:
            value = json.loads(next(self.output))
        except (StopIteration, ValueError, UnicodeError) as error:
            raise MediaFailure(reason, "recognizer", "child_reply") from error
        if isinstance(value, dict) and "error" in value:
            code = value["error"]
            raise MediaFailure(reason, "recognizer", code if code in {"model_load", "native_call"} else "child_reply")
        return value

    def recognize(self, pcm, origin):
        if not 0 < len(pcm) <= 30 * RATE * 2 or len(pcm) % 2:
            raise MediaFailure("media_limit", "recognizer", "input_bound")
        fd = self.proc.stdin.fileno()
        try:
            for block in (f"{len(pcm)}\n".encode(), pcm):
                data = memoryview(block)
                while data:
                    if select.select([], [fd], [], min(.2, self.clock.remaining()))[1]:
                        data = data[os.write(fd, data[:8192]):]
        except OSError as error:
            raise MediaFailure("media_recognition_failed", "recognizer", "child_send") from error
        items = self.reply()
        if not isinstance(items, list) or len(items) > 10_000:
            raise MediaFailure("media_recognition_failed", "recognizer", "native_segments")
        result = Replies()
        limit = origin + Fraction(len(pcm), 2 * RATE)
        for item in items:
            # Every segment must have the shape `[int, int, str, list]`, including one dropped below (SPEC-012 step 2).
            # The time order is not part of the shape: an empty, inverted or negative interval is dropped or clipped
            # below and counted (SPEC-010 amendment 3), and the model chunk sets no bound on the times beyond that:
            # they are bounded by the audio actually sent.
            if (check := shape_check(item)) is not None:
                raise MediaFailure("media_recognition_failed", "recognizer", "native_segment", check)
            first, last = item[:2]
            if last <= first or last <= 0:
                # 2a: empty or inverted. 2b: wholly before the audio. Neither reaches the text or word checks.
                result.counts["degenerate_dropped" if last <= first else "dropped_before_start"] += 1
                result.counts["dropped_chars"] += len(" ".join(item[2].split()))
                continue
            if first < 0:
                # 2c: starting before the audio. 0 is the start of the PCM sent, a real bound.
                first = 0
                result.counts["clipped_starts"] += 1
            start, end = (origin + Fraction(t, 100) for t in (first, last))
            # Whisper pads inputs shorter than its internal minimum and can return an end past the
            # chunk. Remove output starting at or after the actual PCM end and clip an intersecting
            # endpoint to it before rebasing the half-open interval.
            if start >= limit:
                result.counts["dropped_after_end"] += 1
                continue
            if end > limit:
                end = limit
                result.counts["clipped_ends"] += 1
            if any(ord(c) == 127 or (ord(c) < 32 and c not in "\t\n\r\v\f") for c in item[2]):
                raise MediaFailure("media_recognition_failed", "recognizer", "native_text")
            text = " ".join(item[2].split())
            if text:
                words = self.words(item[3], origin, start, end, text)
                if item[3] and not words:
                    result.counts["alignments_dropped"] += 1
                result.append(AlignedSegment(start, end, text, words))
        return result

    def words(self, items, origin, start, end, text):
        if len(items) > 10_000:
            raise MediaFailure("media_recognition_failed", "recognizer", "native_alignment")
        words = []
        for item in items:
            if (not isinstance(item, list) or len(item) != 2 or type(item[0]) is not int
                    or item[0] < 0 or not isinstance(item[1], str)):
                raise MediaFailure("media_recognition_failed", "recognizer", "native_alignment")
            words.append((origin + Fraction(item[0], 100), item[1]))
        if (" ".join("".join(literal for _, literal in words).split()) != text
                or any(not start <= time < end for time, _ in words)
                or any(a > b for (a, _), (b, _) in zip(words, words[1:]))):
            return ()
        return tuple(words)


@contextmanager
def start_recognition(model, clock, gpu=False):
    path, key = model
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as error:
        raise MediaFailure("media_dependency_unavailable", "recognizer", "model_open") from error
    with os.fdopen(fd, "rb"):
        if identity(os.fstat(fd)) != key:
            raise MediaFailure("media_dependency_unavailable", "recognizer", "model_identity")
        # The watchdog stays responsive during native model calls, and the
        # recognizer opens the pinned inode via the inherited descriptor.
        command = [
            sys.executable, "-B", "-m", "memory_os.speech.child", "guard-fd",
            str(os.getpid()), str(fd), sys.executable, "-B", "-m", "memory_os.speech.child",
            "recognize", "0", str(fd), json.dumps(key), "1" if gpu else "0",
        ]
        with process(command, "recognizer", pass_fds=(fd,)) as proc:
            os.set_blocking(proc.stdin.fileno(), False)
            child = Recognition(proc, clock)
            if child.reply("media_dependency_unavailable") != {"ready": True}:
                raise MediaFailure("media_dependency_unavailable", "recognizer", "model_load")
            yield child
            proc.stdin.close()
            if wait(proc, clock):
                raise MediaFailure("media_recognition_failed", "recognizer", "child_exit")
