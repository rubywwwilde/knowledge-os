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
    # The seam re-read (`runtime.bridge_view`) reads voiced frames through its own import of the function.
    monkeypatch.setattr(runtime, "voice_frames", windows.voice_frames)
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


# The counts of amendment 3's extension (the view ordering) and of amendment 4 (the floor): zero unless a case names them.
ORDERING_COUNTS = ("self_overlap_trimmed", "self_overlap_ms", "subms_dropped", "subms_chars",
                   "floor_trimmed", "floor_ms", "floor_handed", "floor_dropped", "floor_chars")


def completed(trace, **named):
    """The `SPEECH_RECOGNITION_COMPLETED` data of a run. It asserts the nine counts above at 0, unless the case names
    other values (amendment 4, R-3), so every unstubbed run proves that nothing was reordered or moved."""
    data = next(data for block, data in trace if block == "SPEECH_RECOGNITION_COMPLETED")
    assert {key: data[key] for key in ORDERING_COUNTS} == {**dict.fromkeys(ORDERING_COUNTS, 0), **named}
    return data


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
        [0, 5, 1, []], [0, 5, " a", {}],
        # a segment the drop step would remove is still checked for its shape first. The empty, inverted and negative
        # intervals that stood here are accepted since SPEC-010 amendment 3 (see the cases below).
        [3000, 3100, " a", {}],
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
    outcome, *_ = convert(monkeypatch, 60, first([0, 5.0, " a", []]))
    assert outcome.diagnostic == "native_segment" and outcome.check == "end_type"


# --- AC-15 (h): the shape checks still refuse, and each names its check ---------------------------------

SHAPES = [
    ("seg", "item_type"), (1, "item_type"), ({"start": 0}, "item_type"),
    ([1], "item_arity"), (["x"], "item_arity"), ([0, 1, " a"], "item_arity"), ([0, 1, " a", [], 1], "item_arity"),
    ([True, 5, " a", []], "start_type"), ([0.0, 5, " a", []], "start_type"),
    ([0, 5.0, " a", []], "end_type"), ([0, True, " a", []], "end_type"),
    ([0, 5, 1, []], "text_type"), ([0, 5, None, []], "text_type"),
    ([0, 5, " a", {}], "words_type"), ([3000, 3100, " a", {}], "words_type"),
    # the first failing test wins
    ([True, 5.0, 1, {}], "start_type"), ([0, 5.0, 1, {}], "end_type"), ([0, 5, 1, {}], "text_type"),
]


@pytest.mark.parametrize(("item", "check"), SHAPES)
def test_ac15h_a_malformed_segment_is_refused_as_native_segment_with_its_check(monkeypatch, item, check):
    outcome, stage, trace, _ = convert(monkeypatch, 60, lambda call, seconds: [item] if call == 0 else [])
    assert isinstance(outcome, MediaFailure)
    assert (outcome.reason, outcome.stage, outcome.diagnostic, outcome.check) == (
        "media_recognition_failed", "recognizer", "native_segment", check)
    assert stage.rows == [] and all(block != "SPEECH_RECOGNITION_COMPLETED" for block, _ in trace)


def test_ac15h_a_failure_without_a_check_has_none():
    assert MediaFailure("media_recognition_failed", "recognizer", "native_segments").check is None


# --- accepted: dropped, clipped and de-anchored ---------------------------------------------------

def accepted(monkeypatch, *items):
    """Convert 20 s of audio (one request, so the audio end is 2000 centiseconds)."""
    outcome, stage, trace, _ = convert(monkeypatch, 20, first(*items))
    assert isinstance(outcome, tuple), getattr(outcome, "diagnostic", outcome)
    counts = completed(trace)
    return outcome[1], {key: counts[key] for key in ("clipped_ends", "dropped_after_end", "alignments_dropped")}


def accepted_all(monkeypatch, *items):
    """As `accepted`, with every count of the reply rule, and the published `(start_ms, end_ms, text)` rows."""
    outcome, stage, trace, _ = convert(monkeypatch, 20, first(*items))
    assert isinstance(outcome, tuple), getattr(outcome, "diagnostic", outcome)
    counts = completed(trace)
    return [(s.start_ms, s.end_ms, s.text) for s in outcome[1]], {key: counts[key] for key in recognizer.COUNTS}


def zeros(**counts):
    return {**dict.fromkeys(recognizer.COUNTS, 0), **counts}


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
    assert segments.counts == zeros(clipped_ends=1, dropped_after_end=1)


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


# --- AC-15 (a) to (g), (i) to (k): an empty, inverted or negative interval is dropped or clipped and counted ----

def test_ac15a_an_empty_segment_after_a_good_one_is_dropped_and_counted():
    result = direct([[0, 100, " a", []], [500, 500, " b", []]], 10)
    assert [tuple(s) for s in result] == [(Fraction(0), Fraction(1), "a")]
    assert result.counts == zeros(degenerate_dropped=1, dropped_chars=1)


def test_ac15b_an_inverted_segment_is_dropped_with_its_text_counted():
    result = direct([[600, 500, " hello there", []]], 10)
    assert list(result) == [] and result.counts == zeros(degenerate_dropped=1, dropped_chars=11)


def test_ac15c_an_empty_segment_with_blank_text_adds_no_characters():
    result = direct([[500, 500, "  ", []]], 10)
    assert list(result) == [] and result.counts == zeros(degenerate_dropped=1)


def test_ac15d_a_start_below_zero_is_clipped_to_the_start_of_the_pcm():
    result = direct([[-1, 5, " a", []]], 10)
    assert [tuple(s) for s in result] == [(Fraction(0), Fraction(5, 100), "a")]
    assert result.counts == zeros(clipped_starts=1)


def test_ac15d_the_clip_is_to_the_start_of_the_pcm_sent_not_to_the_recording():
    result = direct([[-1, 5, " a", []]], 10, origin=Fraction(7))
    assert [tuple(s) for s in result] == [(Fraction(7), Fraction(705, 100), "a")]


@pytest.mark.parametrize("item", [[-10, 0, " a", []], [-10, -2, " a", []]])
def test_ac15e_a_segment_wholly_before_the_audio_is_dropped_and_counted(item):
    result = direct([item], 10)
    assert list(result) == [] and result.counts == zeros(dropped_before_start=1, dropped_chars=1)


def test_ac15e_an_inverted_segment_below_zero_is_degenerate_first():
    result = direct([[-2, -10, " a", []]], 10)
    assert result.counts == zeros(degenerate_dropped=1, dropped_chars=1)


@pytest.mark.parametrize("item", [[3000, 3000, " a", []], [3000, 2000, " a", []]])
def test_ac15f_a_degenerate_segment_past_the_audio_end_counts_as_degenerate_not_as_after_the_end(item):
    result = direct([item], 10)
    assert list(result) == [] and result.counts == zeros(degenerate_dropped=1, dropped_chars=1)


def test_ac15g_a_dropped_degenerate_segment_may_carry_bad_text_or_a_word_item():
    result = direct([[500, 500, "a\x00b", [[0, 5]]], [-5, -5, "x\x7f", [["not", "a"]]]], 10)
    assert list(result) == [] and result.counts == zeros(degenerate_dropped=2, dropped_chars=3 + 2)


def test_ac15_a_kept_segment_still_fails_on_its_text_and_words():
    with pytest.raises(MediaFailure) as raised:
        direct([[0, 100, "a\x00b", []]], 10)
    assert raised.value.diagnostic == "native_text"
    with pytest.raises(MediaFailure) as raised:
        direct([[-1, 100, " a", [[-1, " a"]]]], 10)
    assert raised.value.diagnostic == "native_alignment"


def test_ac15d_a_clipped_segment_keeps_words_inside_its_interval():
    (segment,) = direct([[-3, 100, " a b", [[0, " a"], [50, " b"]]]], 10)
    assert segment.words == ((Fraction(0), " a"), (Fraction(1, 2), " b"))


def test_ac15i_a_degenerate_segment_in_a_reply_does_not_fail_the_conversion(monkeypatch):
    outcome, stage, trace, _ = convert(monkeypatch, 60, lambda call, seconds: (
        [[0, 100, " a", []], [500, 500, " b", []]] if call == 0 else []))
    assert isinstance(outcome, tuple)
    assert [(s.start_ms, s.end_ms, s.text) for s in outcome[1]] == [(0, 1000, "a")]
    assert all(block != "MEDIA_BOUNDARY_FAILED" for block, _ in trace)
    counts = completed(trace)
    assert (counts["degenerate_dropped"], counts["dropped_chars"]) == (1, 1)
    assert (counts["dropped_before_start"], counts["clipped_starts"]) == (0, 0)


def test_ac15k_counts_sum_over_the_core_reads_and_the_seam_reread(monkeypatch):
    # Core 0 (origin 0) and core 1 (origin 23) disagree about [24, 26): no text matches, so the seam is read again
    # (14 s of audio) and, with no word times to join on and every frame voiced, cut. Every read carries one
    # degenerate segment: 3 characters in each core read, 4 in the re-read.
    def replies(call, seconds):
        degenerate = [500, 500, " abcd" if seconds == 14 else " abc", []]
        if call == 0:
            return [[2400, 2600, " Shut the gate", []], degenerate]
        if call == 1:
            return [[160, 300, " Open the valve", []], degenerate]
        return [degenerate]

    outcome, stage, trace, calls = convert(monkeypatch, 60, replies)
    assert isinstance(outcome, tuple)
    assert [seconds for _, seconds in calls] == [27, 29, 14, 12]
    counts = completed(trace)
    assert (counts["seam_rereads"], counts["seam_cuts"]) == (1, 1)
    assert (counts["degenerate_dropped"], counts["dropped_chars"]) == (4, 3 * 3 + 4)


# --- AC-15 (j): through the door, a refused reply names its check on MEDIA_BOUNDARY_FAILED --------------------


@pytest.mark.parametrize(("item", "check"), [("seg", "item_type"), ([1], "item_arity"), ([True, 5, " a", []], "start_type"),
                                              ([0, 5.0, " a", []], "end_type"), ([0, 5, 1, []], "text_type"),
                                              ([0, 5, " a", {}], "words_type")])
def test_ac15j_a_refused_reply_ends_the_door_run_with_its_check_and_no_staged_row(monkeypatch, tmp_path, item, check):
    from hashlib import sha256
    import threading
    from memory_os import door_steps
    from memory_os.door_store import DoorStore
    from memory_os.speech.probe_decode import Probe

    parsed = Probe("audio", "wav", 0, Fraction(0), "sample_clock", Fraction(60), 1, ("test", "test"))
    source = tmp_path / "invented.wav"
    source.write_bytes(b"an invented source for the reply tests")
    digest = sha256(source.read_bytes()).hexdigest()
    convert(monkeypatch, 1, lambda call, seconds: [])        # installs the stand-ins; its own run is not used
    replies = {"item": item}

    def blocks(self, *_):
        for sample in range(60):
            self.samples += RATE
            yield Fraction(sample), bytes(2 * RATE)
        self.end = self.duration = Fraction(60)

    monkeypatch.setattr(Decode, "blocks", blocks)
    monkeypatch.setattr(runtime, "check_model", lambda clock: "model")
    monkeypatch.setattr(runtime, "use_gpu", lambda: False)
    monkeypatch.setattr(runtime, "tool_prefix", lambda: ("ffprobe", "ffmpeg"))
    monkeypatch.setattr(runtime, "probe", lambda *_: parsed)
    real = Recognition.recognize

    @contextmanager
    def stand_in(model, clock, gpu=False):
        child = Recognition.__new__(Recognition)
        child.clock = clock
        with open(devnull, "wb") as writable:
            child.proc = SimpleNamespace(stdin=writable)
            child.reply = lambda: [replies["item"]]
            yield SimpleNamespace(recognize=lambda pcm, origin: real(child, pcm, origin))

    monkeypatch.setattr(runtime, "start_recognition", stand_in)
    (tmp_path / "store").mkdir()
    store = DoorStore(tmp_path / "store")
    events = []
    try:
        _, item_id, _, _ = store.receive(str(source), digest, "media")
        row = store.item(item_id)
        store.started(row, "unit")
        checkpoints = store.fenced_checkpoints(row, "unit", threading.Condition())
        result = door_steps._speech_convert(row, lambda importance, block, **data: events.append((block, data)),
                                            checkpoints, None, None)
        assert (result.outcome, result.reason) == ("failed", "media_recognition_failed")
        assert [data for block, data in events if block == "MEDIA_BOUNDARY_FAILED"] == [
            {"stage": "recognizer", "reason": "media_recognition_failed", "error_class": "native_segment",
             "check": check}]
        assert store.db.execute("SELECT count(*) FROM speech_checkpoints").fetchone()[0] == 0
    finally:
        store.close()


def test_ac15j_a_failure_without_a_check_writes_no_check_key(monkeypatch, tmp_path):
    from memory_os import door_steps

    def refuse(*_, **__):
        raise MediaFailure("media_recognition_failed", "recognizer", "native_segments")

    source = tmp_path / "x.wav"
    source.write_bytes(b"x")
    monkeypatch.setattr(runtime, "transcribe", refuse)
    events = []
    door_steps._speech_convert({"source": str(source), "sha256": "0" * 64, "epoch": 1},
                               lambda importance, block, **data: events.append((block, data)), None, None, None)
    assert [data for block, data in events if block == "MEDIA_BOUNDARY_FAILED"] == [
        {"stage": "recognizer", "reason": "media_recognition_failed", "error_class": "native_segments"}]
