"""The reply rule of SPEC-012: every time is bounded by the audio sent, not by the model chunk.

The harness at the top is test code only: it builds `runtime.run` in the test process and replaces
`runtime.start_recognition` with a stand-in whose child replies are given by the test. The service
reads no setting, variable or argument for it.
"""

from contextlib import contextmanager
import inspect
from fractions import Fraction
from os import devnull
from time import monotonic
from types import SimpleNamespace

import pytest

from memory_os.speech import recognizer, runtime, windows
from memory_os.speech.probe_decode import Clock, Decode, MediaFailure, Probe, RATE
from memory_os.speech.recognizer import Recognition


class Stage:
    """The checkpoint store of one conversion: committed rows and invalidations."""

    def __init__(self):
        self.rows = []
        self.invalidations = 0

    def load(self):
        return list(self.rows)

    def commit(self, row):
        assert row["core"] == len(self.rows)
        self.rows.append(row)

    def invalidate(self):
        self.rows.clear()
        self.invalidations += 1


def convert(monkeypatch, seconds, replies, *, stage=None, emit=None):
    """Run the controller over `seconds` of voiced audio.

    `replies(call, pcm_seconds)` returns the raw reply of the recognizer child to its `call`-th
    request (counted from 0), which carried `pcm_seconds` of audio. Returns `(outcome, stage, trace,
    calls)`; `outcome` is the `(info, segments)` of `run` or the `MediaFailure` it raised.
    """
    parsed = Probe("audio", "wav", 0, Fraction(0), "sample_clock", Fraction(seconds), 1, ("test", "test"))
    calls = []

    def blocks(self, *_):
        for sample in range(int(seconds)):
            self.samples += RATE
            yield Fraction(sample), bytes(2 * RATE)
        self.end = self.duration = Fraction(seconds)

    @contextmanager
    def stand_in(model, clock, gpu=False):
        child = Recognition.__new__(Recognition)
        child.clock = clock
        with open(devnull, "wb") as writable:
            child.proc = SimpleNamespace(stdin=writable)

            def reply():
                call, pcm_seconds = calls[-1]
                return replies(call, pcm_seconds)

            child.reply = reply
            real = Recognition.recognize

            def recognize(pcm, origin):
                calls.append((len(calls), Fraction(len(pcm), 2 * RATE)))
                return real(child, pcm, origin)

            yield SimpleNamespace(recognize=recognize)

    monkeypatch.setattr(Decode, "blocks", blocks)
    monkeypatch.setattr(windows, "voice_frames", lambda pcm: iter(range(0, len(pcm) // 2, windows.FRAME)))
    monkeypatch.setattr(runtime, "start_recognition", stand_in)
    stage = stage or Stage()
    trace = []
    try:
        outcome = runtime.run(None, parsed, None, Clock(monotonic() + 30), None, False, "recipe", stage, [],
                              emit or (lambda _, block, **data: trace.append((block, data))))
    except MediaFailure as failure:
        outcome = failure
    return outcome, stage, trace, calls


GOOD = [100, 300, " Hello", []]
DIAGNOSED = [2896, 3078, " you", [[2896, " you"]]]  # captured: 29.0 s of audio, end 30.78 s


def first(*items):
    """Replies for one request: a good segment and `items` the first time, nothing after."""
    return lambda call, seconds: [GOOD, *items] if call == 0 else []


def completed(trace):
    return next(data for block, data in trace if block == "SPEECH_RECOGNITION_COMPLETED")


def direct(reply, seconds, origin=Fraction(0)):
    instance = Recognition.__new__(Recognition)
    instance.clock = Clock(monotonic() + 5)
    pcm = bytes(int(2 * RATE * Fraction(seconds)))
    with open(devnull, "wb") as writable:
        instance.proc = SimpleNamespace(stdin=writable)
        instance.reply = lambda: reply
        return instance.recognize(pcm, origin)


# --- refusals: each form still ends the conversion with its class, no note, no staged row --------

REFUSED = {
    "native_segments": [
        {"segments": 1}, "text", [[0, 1, " a", []]] * 10_001,
    ],
    "native_segment": [
        [1], ["x"], [0, 1, " a"], [0, 1, " a", [], 1], [True, 5, " a", []], [0, 5.0, " a", []],
        [0, 5, 1, []], [0, 5, " a", {}], [-1, 5, " a", []], [5, 5, " a", []], [6, 5, " a", []],
        # a segment the drop step would remove is still checked for its shape first
        [3000, 3000, " a", []], [3000, 2000, " a", []], [3000, 3100, " a", {}],
    ],
    "native_text": [[0, 100, "a\x00b", []], [0, 100, "a\x7fb", []], [0, 3000, "tab\x01", []]],
    "native_alignment": [
        [0, 100, " a", [[0, " a"]] * 10_001], [0, 100, " a", ["x"]], [0, 100, " a", [[0]]],
        [0, 100, " a", [[True, " a"]]], [0, 100, " a", [[0.5, " a"]]], [0, 100, " a", [[0, 5]]],
        [0, 100, " a", [[-1, " a"]]],
    ],
}


@pytest.mark.parametrize(("diagnostic", "reply"), [
    (diagnostic, reply) for diagnostic, replies in REFUSED.items() for reply in replies])
def test_a_malformed_reply_is_still_refused_with_its_class_and_leaves_nothing(monkeypatch, diagnostic, reply):
    items = reply if diagnostic == "native_segments" else [reply]
    outcome, stage, trace, _ = convert(monkeypatch, 60, lambda call, seconds: items if call == 0 else [])
    assert isinstance(outcome, MediaFailure)
    assert (outcome.reason, outcome.stage, outcome.diagnostic) == ("media_recognition_failed", "recognizer", diagnostic)
    assert stage.rows == [] and all(block != "SPEECH_RECOGNITION_COMPLETED" for block, _ in trace)


def test_a_malformed_segment_after_a_good_one_is_refused_too(monkeypatch):
    outcome, *_ = convert(monkeypatch, 60, first([5, 5, " a", []]))
    assert outcome.diagnostic == "native_segment"


# --- accepted: dropped, clipped and de-anchored ---------------------------------------------------

def accepted(monkeypatch, *items):
    """Convert 20 s of audio (one request, so the audio end is 2000 centiseconds)."""
    outcome, stage, trace, _ = convert(monkeypatch, 20, first(*items))
    assert isinstance(outcome, tuple), getattr(outcome, "diagnostic", outcome)
    counts = completed(trace)
    return outcome[1], {key: counts[key] for key in ("clipped_ends", "dropped_after_end", "alignments_dropped")}


def test_a_segment_starting_exactly_at_the_audio_end_is_dropped_and_counted(monkeypatch):
    segments, counts = accepted(monkeypatch, [2000, 2050, " tail", []])
    assert [s.text for s in segments] == ["Hello"]
    assert counts == {"clipped_ends": 0, "dropped_after_end": 1, "alignments_dropped": 0}


def test_a_dropped_segment_may_carry_bad_text_or_a_malformed_word_item(monkeypatch):
    segments, counts = accepted(monkeypatch, [2100, 2200, "bad\x00text", [["not", "a", "word"]]],
                                [3500, 3600, " x", [[-5, " x"]] * 3])
    assert [s.text for s in segments] == ["Hello"] and counts["dropped_after_end"] == 2


def test_an_end_past_the_thirty_second_chunk_is_clipped_to_the_audio_not_refused(monkeypatch):
    segments, counts = accepted(monkeypatch, [1500, 4000, " Long", []])
    assert [(s.start_ms, s.end_ms, s.text) for s in segments] == [(1000, 3000, "Hello"), (15000, 20000, "Long")]
    assert counts == {"clipped_ends": 1, "dropped_after_end": 0, "alignments_dropped": 0}


def test_an_end_exactly_at_the_audio_end_is_not_a_clip(monkeypatch):
    _, counts = accepted(monkeypatch, [1500, 2000, " Edge", []])
    assert counts["clipped_ends"] == 0


@pytest.mark.parametrize("words", [
    [[350, " Hello"]],  # before the segment
    [[5000, " Hello"]],  # past the chunk and the audio: no longer a refusal
    [[400, " Hel"], [390, "lo"]],  # out of order
    [[400, " Hallo"]],  # does not spell the text
])
def test_a_word_time_outside_the_segment_or_a_bad_spelling_only_loses_the_anchors(monkeypatch, words):
    segments, counts = accepted(monkeypatch, [400, 600, " Hello", words])
    assert [s.text for s in segments] == ["Hello", "Hello"]
    assert counts["alignments_dropped"] == 1


def test_a_word_anchored_past_the_clipped_end_loses_its_anchor(monkeypatch):
    _, counts = accepted(monkeypatch, [1500, 4000, " Hello", [[2200, " Hello"]]])
    assert counts == {"clipped_ends": 1, "dropped_after_end": 0, "alignments_dropped": 1}


def test_good_anchors_are_kept_and_an_empty_alignment_is_not_a_loss():
    kept, bare = direct([[100, 300, " Hello", [[100, " Hello"]]], [400, 500, " Hi", []]], 5)
    assert kept[2] == "Hello" and kept.words == ((Fraction(1), " Hello"),)
    assert bare.words == ()


def test_the_audio_end_is_compared_exactly_not_in_centiseconds():
    # 1.999 s of audio: a start at 2.00 s is past it, a start at 1.99 s is not, and an end at 2.00 s is a clip.
    segments = direct([[199, 200, " a", []], [200, 210, " b", []]], Fraction(1999, 1000))
    assert [(s[0], s[1], s[2]) for s in segments] == [(Fraction(199, 100), Fraction(1999, 1000), "a")]
    assert segments.counts == {"clipped_ends": 1, "dropped_after_end": 1, "alignments_dropped": 0}


def test_counts_sum_over_every_request_of_the_conversion(monkeypatch):
    def replies(call, seconds):
        late = [int(seconds * 100) + 5, int(seconds * 100) + 9, " y", []]
        return [*([GOOD] if call == 0 else []), *([DIAGNOSED] if call == 1 else []), late]

    outcome, _, trace, calls = convert(monkeypatch, 60, replies)
    assert isinstance(outcome, tuple) and len(calls) == 3
    counts = completed(trace)
    assert (counts["dropped_after_end"], counts["clipped_ends"], counts["alignments_dropped"]) == (3, 1, 0)


# --- the diagnosed reply ----------------------------------------------------------------------------


def test_the_diagnosed_reply_is_clipped_to_the_audio_and_keeps_its_anchor():
    (segment,) = direct([DIAGNOSED], 29)
    assert tuple(segment) == (Fraction(2896, 100), Fraction(29), "you")
    assert segment.words == ((Fraction(2896, 100), " you"),)


def test_the_diagnosed_window_converts_and_its_tail_word_is_not_in_the_transcript(monkeypatch):
    # In a 60 s recording the second request holds 29.0 s: 2 s of context, the 25 s core, 2 s of context.
    def replies(call, seconds):
        if call == 1:
            assert seconds == 29
            return [DIAGNOSED]
        return [GOOD] if call == 0 else []

    outcome, stage, trace, calls = convert(monkeypatch, 60, replies)
    assert isinstance(outcome, tuple)
    assert [seconds for _, seconds in calls] == [27, 29, 12]
    assert [s.text for s in outcome[1]] == ["Hello"]
    assert completed(trace)["clipped_ends"] == 1 and len(stage.rows) == 3


# --- nothing in the service reads a setting for the stand-in -----------------------------------------

def test_the_service_has_no_setting_for_a_stand_in_recognizer():
    source = inspect.getsource(recognizer.start_recognition)
    assert "environ" not in source and "getenv" not in source
    assert '"memory_os.speech.child",\n            "recognize", "0"' in source
    # Only the model path and the accelerator flag, each read in one place (SPEC-064 added the second reader);
    # neither is a setting for a stand-in recognizer.
    assert inspect.getsource(recognizer).count("os.environ") == 2


def test_a_reply_that_lost_its_counts_fails_loudly_instead_of_counting_zeros():
    replies = direct([[100, 300, " Hello", []]], 5)
    counts = dict.fromkeys(recognizer.COUNTS, 0)
    runtime.tally(counts, replies)
    for lost in (list(replies), replies[:1], [*replies]):
        with pytest.raises(AttributeError):
            runtime.tally(counts, lost)
