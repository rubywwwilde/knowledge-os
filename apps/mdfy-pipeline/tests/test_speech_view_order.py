"""SPEC-010 amendment 3, extension: a view is put in order before any seam work, a seam resolution checks its own
output, and the assembly guard names its check (AC-17).

The run-level cases reuse the stand-ins of `test_speech_recognizer_reply.convert`, with one change: the child's
`recognize` returns crafted segments (a `Replies` with exact `Fraction` times, and `AlignedSegment` word times where a
case names them) in place of a parsed reply, so each view is stubbed and the run goes through `runtime.run`. The
expected values of every case are written before the run, in seconds."""

from contextlib import contextmanager
from fractions import Fraction
from time import monotonic
from types import SimpleNamespace

import pytest

from memory_os.speech import runtime, windows
from memory_os.speech.probe_decode import Clock, Decode, MediaFailure, Probe, RATE
from memory_os.speech.recognizer import Replies
from memory_os.speech.windows import AlignedSegment, View, reconcile, reconcile_bridge

from test_speech_recognizer_reply import Stage, completed

ORDER_KEYS = ("self_overlap_trimmed", "self_overlap_ms", "subms_dropped", "subms_chars", "alignments_dropped")


def F(value):
    return Fraction(str(value))


def seg(start, end, text, *words):
    """A native segment as the recognizer returns it: word-less unless `words` are `(time, literal)`."""
    return AlignedSegment(F(start), F(end), text, tuple((F(time), literal) for time, literal in words))


def converted(monkeypatch, seconds, segments, *, stage=None):
    """Run the controller over `seconds` of voiced audio. `segments(call, origin, pcm_seconds)` returns the crafted
    segments of the `call`-th request. Returns `(outcome, stage, trace, calls)`, the outcome being `(info, segments)`
    or the `MediaFailure` raised."""
    parsed = Probe("audio", "wav", 0, Fraction(0), "sample_clock", Fraction(seconds), 1, ("test", "test"))
    calls = []

    def blocks(self, *_):
        for sample in range(int(seconds)):
            self.samples += RATE
            yield Fraction(sample), bytes(2 * RATE)
        self.end = self.duration = Fraction(seconds)

    @contextmanager
    def stand_in(model, clock, gpu=False):
        def recognize(pcm, origin):
            call, length = len(calls), Fraction(len(pcm), 2 * RATE)
            calls.append((call, origin, length))
            reply = Replies()
            reply.extend(segments(call, origin, length))
            return reply

        yield SimpleNamespace(recognize=recognize)

    monkeypatch.setattr(Decode, "blocks", blocks)
    monkeypatch.setattr(windows, "voice_frames", lambda pcm: iter(range(0, len(pcm) // 2, windows.FRAME)))
    monkeypatch.setattr(runtime, "voice_frames", windows.voice_frames)
    monkeypatch.setattr(runtime, "start_recognition", stand_in)
    stage = stage or Stage()
    trace = []
    emit = lambda _, block, **data: trace.append((block, data))  # noqa: E731

    def attempt(prefix):
        return runtime.run(None, parsed, None, Clock(monotonic() + 30), None, False, "recipe", stage, prefix, emit)

    try:
        try:
            outcome = attempt(stage.load())
        except runtime.InvalidPrefix as error:
            # As `transcribe` does: invalidate the staged prefix once, trace it, and run again from nothing.
            stage.invalidate()
            trace.append(("SPEECH_CHECKPOINT_INVALIDATED", {"reason": str(error)}))
            outcome = attempt([])
    except MediaFailure as failure:
        outcome = failure
    return outcome, stage, trace, calls


def only_first(*segments):
    return lambda call, origin, seconds: list(segments) if call == 0 else []


def published(stage):
    return [(Fraction(a), Fraction(b), text) for row in stage.rows for a, b, text in row["segments"]]


FLOOR_KEYS = ("floor_trimmed", "floor_ms", "floor_handed", "floor_dropped", "floor_chars")


def counts_of(trace):
    """The ordering counts of a run, with the five floor counts asserted at 0 (amendment 4, R-3)."""
    data = next(data for block, data in trace if block == "SPEECH_RECOGNITION_COMPLETED")
    assert {key: data[key] for key in FLOOR_KEYS} == dict.fromkeys(FLOOR_KEYS, 0)
    return {key: data[key] for key in ORDER_KEYS}


def zeros(**counts):
    return {**dict.fromkeys(ORDER_KEYS, 0), **counts}


# ---- (a) to (d'): one core, 20 s ------------------------------------------------------------------------------


def test_ac17a_a_self_overlap_is_trimmed_and_counted(monkeypatch):
    outcome, stage, trace, _ = converted(monkeypatch, 20, only_first(seg(0, 5, "a"), seg(3, 8, "b")))
    assert isinstance(outcome, tuple)
    assert published(stage) == [(F(0), F(5), "a"), (F(5), F(8), "b")]
    assert counts_of(trace) == zeros(self_overlap_trimmed=1, self_overlap_ms=2000)


def test_ac17b_a_segment_wholly_inside_the_previous_one_is_dropped(monkeypatch):
    outcome, stage, trace, _ = converted(monkeypatch, 20, only_first(seg(0, 8, "a"), seg(3, 5, "b")))
    assert isinstance(outcome, tuple)
    assert published(stage) == [(F(0), F(8), "a")]
    assert counts_of(trace) == zeros(self_overlap_trimmed=1, self_overlap_ms=2000, subms_dropped=1, subms_chars=1)


def test_ac17c_a_sub_millisecond_segment_is_dropped_without_a_trim(monkeypatch):
    tiny = AlignedSegment(Fraction(10), Fraction(10) + Fraction(1, 4000), "b", ())
    assert runtime.ms(tiny[0]) == runtime.ms(tiny[1]) == 10000
    outcome, stage, trace, _ = converted(monkeypatch, 20, only_first(seg(0, 5, "a"), tiny))
    assert isinstance(outcome, tuple)
    assert published(stage) == [(F(0), F(5), "a")]
    assert counts_of(trace) == zeros(subms_dropped=1, subms_chars=1)


def test_ac17d_a_worded_segment_moved_past_a_word_loses_its_word_times(monkeypatch):
    outcome, stage, trace, _ = converted(monkeypatch, 20, only_first(
        seg(0, 5, "a"), seg(4, 7, "b c", (4, " b"), (6, " c"))))
    assert isinstance(outcome, tuple)
    assert published(stage) == [(F(0), F(5), "a"), (F(5), F(7), "b c")]
    assert counts_of(trace) == zeros(self_overlap_trimmed=1, self_overlap_ms=1000, alignments_dropped=1)


def test_ac17d2_a_worded_segment_moved_keeps_its_anchors_when_every_word_is_after_the_new_start(monkeypatch):
    kept = []
    real = runtime.order_view
    monkeypatch.setattr(runtime, "order_view", lambda segments, counts: kept.append(real(segments, counts)) or kept[-1])
    outcome, stage, trace, _ = converted(monkeypatch, 20, only_first(
        seg(0, 5, "a"), seg(4.5, 7, "b c", (5, " b"), (6, " c"))))
    assert isinstance(outcome, tuple)
    assert published(stage) == [(F(0), F(5), "a"), (F(5), F(7), "b c")]
    assert counts_of(trace) == zeros(self_overlap_trimmed=1, self_overlap_ms=500)
    moved = kept[0][1]
    assert (moved[0], moved[1], moved[2]) == (F(5), F(7), "b c") and moved.words == ((F(5), " b"), (F(6), " c"))


# ---- (e) and (e'): two cores ---------------------------------------------------------------------------------


def test_ac17e_two_cores_the_shape_of_the_second_live_failure(monkeypatch):
    # Core 0's view holds (a)'s pair inside its core and nothing else near the seam, so the seam reconciles.
    outcome, stage, trace, calls = converted(monkeypatch, 47, only_first(seg(0, 5, "a"), seg(3, 8, "b")))
    assert isinstance(outcome, tuple) and len(calls) == 2
    assert published(stage) == [(F(0), F(5), "a"), (F(5), F(8), "b")]
    ready = [data for block, data in trace if block == "SPEECH_CORE_READY"]
    assert ready[0]["core"] == 0 and ready[0]["segments"] == 2
    assert counts_of(trace) == zeros(self_overlap_trimmed=1, self_overlap_ms=2000)


def test_ac17e2_two_cores_a_cross_view_overlap_of_a_seam_resolution_is_cut(monkeypatch):
    def segments(call, origin, seconds):
        return {0: [seg(22, 24.75, "one"), seg(24.75, 25.6, "beta")],
                1: [seg(24.7, 24.78, "beta"), seg(26, 28, "two")]}.get(call, [])

    outcome, stage, trace, calls = converted(monkeypatch, 50, segments)
    assert isinstance(outcome, tuple), getattr(outcome, "diagnostic", outcome)
    ready = [data for block, data in trace if block == "SPEECH_CORE_READY"]
    # The partition: S = 25 s, core 0's bounds (0, 27) and core 1's bounds (23, 50).
    assert [(d["end_ms"], d["context_start_ms"], d["context_end_ms"]) for d in ready[:2]] == [
        (25000, 0, 27000), (50000, 23000, 50000)]
    assert [length for _, _, length in calls] == [27, 27, 14]
    # The right view's reading of "beta" would overlap "one": the resolution refuses it, the re-read finds nothing,
    # and the seam is cut. Nothing moves, since the four candidates are word-less and do not overlap.
    names = [block for block, _ in trace]
    assert names.index("SPEECH_SEAM_REREAD") < names.index("SPEECH_SEAM_CUT") < names.index("SPEECH_CORE_READY")
    assert [data for block, data in trace if block == "SPEECH_SEAM_REREAD"][0]["segments"] == 0
    assert [data for block, data in trace if block == "SPEECH_SEAM_CUT"] == [{
        "core": 0, "end_ms": 25000, "segments": 2, "cut_split": 0, "cut_kept_whole": 1, "suppressed": 0,
        "suppressed_ms": 0, "repeated_ms": 0, "recovered": False}]
    assert [[s[2] for s in row["segments"]] for row in stage.rows] == [["one", "beta"], ["two"]]
    assert published(stage) == [(F(22), F(24.75), "one"), (F(24.75), F(25.6), "beta"), (F(26), F(28), "two")]
    assert counts_of(trace) == zeros()


# ---- (f) a re-read through the real `bridge_view` -------------------------------------------------------------


def test_ac17f_the_bridge_view_is_ordered_and_the_bridge_join_publishes_an_ordered_core(monkeypatch):
    left = View(F(0), F(25), (F(0), F(27)), [(F(10), F(12), "early"), (F(23), F(24.2), "alpha")])
    right = View(F(25), F(50), (F(23), F(50)), [(F(23.5), F(25.3), "gamma"), (F(29), F(31), "delta")])
    # The views alone conflict: "alpha" overlaps "gamma", which crosses S, and the texts do not match.
    with pytest.raises(MediaFailure) as raised:
        reconcile(left, right)
    assert raised.value.diagnostic == "seam_conflict"
    assert right.segments == [(F(23.5), F(25.3), "gamma"), (F(29), F(31), "delta")]
    # Every 30 ms frame of the 14 s bridge PCM is voiced, except frames 200-215 and 334-349: [24.0, 24.48) and
    # [28.02, 28.5). `runtime.bridge_view` reads voiced frames through its own import of the function.
    monkeypatch.setattr(runtime, "voice_frames", lambda pcm: iter(
        offset for offset in range(0, len(pcm) // 2, windows.FRAME)
        if not 200 <= offset // windows.FRAME < 216 and not 334 <= offset // windows.FRAME < 350))
    window = windows.Window(1, F(25), F(50), F(25), memoryview(bytes(2 * RATE * 25)), (), "")
    left_pcm = (F(18), bytes(2 * RATE * 7))
    asked = []

    def recognize(pcm, origin):
        asked.append((origin, Fraction(len(pcm), 2 * RATE)))
        reply = Replies()
        reply.extend([seg(24.3, 24.9, "x"), seg(24.6, 24.95, "y")])
        return reply

    child = SimpleNamespace(recognize=recognize)
    counts = {"recognition_calls": 0, "max_asr_input_bytes": 0, "vad_suppressed": 0,
              **dict.fromkeys(runtime.COUNTS, 0), **dict.fromkeys(ORDER_KEYS[:4], 0)}
    bridge = runtime.bridge_view(window, left_pcm, lambda: child, counts)
    assert [tuple(s) for s in bridge.segments] == [(F(24.3), F(24.9), "x"), (F(24.9), F(24.95), "y")]
    assert asked == [(F(18), 14)]
    assert (counts["self_overlap_trimmed"], counts["self_overlap_ms"], counts["recognition_calls"]) == (1, 300, 1)
    owned, _ = reconcile_bridge(left, right, bridge)
    # The joins are at the two quiet gaps, midpoints 24.24 and 28.26.
    assert [tuple(s) for s in owned] == [(F(10), F(12), "early"), (F(23), F(24.2), "alpha"),
                                         (F(24.3), F(24.9), "x"), (F(24.9), F(24.95), "y")]
    assert right.segments == [(F(29), F(31), "delta")]
    runtime.Accumulator().add(owned)


def test_ac17f2_without_the_ordering_the_resolution_check_alone_refuses_the_overlapping_bridge_join():
    left = View(F(0), F(25), (F(0), F(27)), [(F(10), F(12), "early"), (F(23), F(24.2), "alpha")])
    right = View(F(25), F(50), (F(23), F(50)), [(F(23.5), F(25.3), "gamma"), (F(29), F(31), "delta")])
    voiced = ((F(18), F(24)), (F(24.48), F(28.02)), (F(28.5), F(32)))
    bridge = View(F(25), F(50), (F(18), F(32)), [(F(24.3), F(24.9), "x"), (F(24.6), F(24.95), "y")], voiced=voiced)
    with pytest.raises(MediaFailure) as raised:
        reconcile_bridge(left, right, bridge)
    assert (raised.value.reason, raised.value.stage, raised.value.diagnostic) == (
        "media_recognition_failed", "windows", "seam_conflict")
    assert [tuple(s) for s in right.segments] == [(F(23.5), F(25.3), "gamma"), (F(29), F(31), "delta")]


# ---- (g) the guard ---------------------------------------------------------------------------------------------


def test_ac17g_the_assembly_guard_names_its_check():
    with pytest.raises(MediaFailure) as raised:
        runtime.Accumulator().add([(0, 5, "a"), (3, 8, "b")])
    assert (raised.value.reason, raised.value.stage, raised.value.diagnostic, raised.value.check) == (
        "media_recognition_failed", "assembly", "segment_order", "overlap")
    with pytest.raises(MediaFailure) as raised:
        runtime.Accumulator().add([(Fraction(10), Fraction(10) + Fraction(1, 4000), "b")])
    assert (raised.value.diagnostic, raised.value.check) == ("segment_order", "zero_ms")


def test_ac17g_overlap_is_tested_first_and_a_prefix_still_raises_invalid_prefix():
    with pytest.raises(MediaFailure) as raised:
        runtime.Accumulator().add([(0, 5, "a"), (4, Fraction(4) + Fraction(1, 4000), "b")])
    assert raised.value.check == "overlap"
    for rows in ([(0, 5, "a"), (3, 8, "b")], [(Fraction(10), Fraction(10) + Fraction(1, 4000), "b")]):
        with pytest.raises(runtime.InvalidPrefix, match="checkpoint_segments"):
            runtime.Accumulator().add(rows, from_prefix=True)


def test_ac17g_a_view_that_skips_order_view_is_repaired_at_commit_by_step_f(monkeypatch):
    # Since amendment 4, `commit` puts the owned segments above the floor before the guard sees them: an overlap that
    # a stand-in `recognize` lets through is moved, counted in `floor_trimmed`, and published.
    monkeypatch.setattr(runtime, "recognize", lambda window, get_child, counts: View(
        window.start, window.end, (window.start, window.end), [(F(0), F(5), "a"), (F(3), F(8), "b")]))
    outcome, stage, trace, _ = converted(monkeypatch, 20, only_first())
    assert isinstance(outcome, tuple)
    assert published(stage) == [(F(0), F(5), "a"), (F(5), F(8), "b")]
    completed(trace, floor_trimmed=1, floor_ms=2000)


# ---- (h) unchanged ------------------------------------------------------------------------------------------


def test_ac17h_an_ordinary_run_leaves_the_four_counts_at_zero(monkeypatch):
    outcome, stage, trace, _ = converted(monkeypatch, 47, only_first(seg(0, 5, "a"), seg(6, 8, "b")))
    assert isinstance(outcome, tuple)
    assert published(stage) == [(F(0), F(5), "a"), (F(6), F(8), "b")]
    assert counts_of(trace) == zeros()


# ---- (i) the resolution check alone ---------------------------------------------------------------------------


@pytest.mark.parametrize(("owned", "following", "seam"), [
    ([(F(0), F(5), "a"), (F(4), F(6), "b")], [], 5),
    ([(F(0), F(5), "a")], [(F(4.9), F(7), "c")], 4),
    ([(F(0), F(5), "a")], [(F(30), F(30) + Fraction(1, 4000), "c")], 25),
    ([(F(4), F(6), "a"), (F(0), F(4), "b")], [(F(26), F(28), "c")], 25),    # amendment 4, R-2: not in order as given
    ([(F(5), F(5) + Fraction(1, 4000), "a")], [], 25),
    ([], [(F(26), F(28), "c"), (F(27), F(29), "d")], 25),
])
def test_ac17i_a_resolution_that_overlaps_or_is_empty_after_rounding_is_refused(owned, following, seam):
    with pytest.raises(MediaFailure) as raised:
        windows.check_resolution(owned, following, F(seam))
    assert (raised.value.reason, raised.value.stage, raised.value.diagnostic) == (
        "media_recognition_failed", "windows", "seam_conflict")


@pytest.mark.parametrize(("owned", "following", "seam"), [
    ([(F(0), F(5), "a")], [(F(5), F(7), "c")], 5),
    ([(F(0), F(5), "a")], [(F(2), F(4), "context copy")], 5),       # a following segment before S is not checked
    ([], [], 5),
])
def test_ac17i_an_ordered_resolution_passes(owned, following, seam):
    windows.check_resolution(owned, following, F(seam))


# ---- `order_view` on its own ---------------------------------------------------------------------------------


def fresh():
    return dict.fromkeys(ORDER_KEYS, 0)


def test_order_view_sorts_by_start_and_does_not_count_an_unordered_but_disjoint_reply():
    counts = fresh()
    result = windows.order_view([(F(6), F(7), "z"), (F(1), F(3), "a")], counts)
    assert [tuple(s) for s in result] == [(F(1), F(3), "a"), (F(6), F(7), "z")] and counts == fresh()


def test_order_view_keeps_equal_starts_in_the_replys_order_and_trims_the_second():
    counts = fresh()
    result = windows.order_view([(F(1), F(3), "first"), (F(1), F(4), "second")], counts)
    assert [tuple(s) for s in result] == [(F(1), F(3), "first"), (F(3), F(4), "second")]
    assert counts == zeros(self_overlap_trimmed=1, self_overlap_ms=2000)


def test_order_view_does_not_move_the_running_end_back_for_a_dropped_segment():
    counts = fresh()
    result = windows.order_view([(F(0), F(8), "a"), (F(3), F(5), "b"), (F(7), F(9), "c")], counts)
    assert [tuple(s) for s in result] == [(F(0), F(8), "a"), (F(8), F(9), "c")]
    assert counts == zeros(self_overlap_trimmed=2, self_overlap_ms=2000 + 1000, subms_dropped=1, subms_chars=1)


def test_order_view_leaves_an_ordered_view_alone_and_returns_plain_tuples_as_tuples():
    counts = fresh()
    view = [(F(0), F(1), "a"), (F(1), F(2), "b")]
    assert windows.order_view(view, counts) == view and counts == fresh()
    moved = windows.order_view([(F(0), F(5), "a"), (F(4), F(6), "b")], counts)[1]
    assert type(moved) is tuple and moved == (F(5), F(6), "b")


def test_order_view_counts_the_characters_of_a_dropped_segment_after_whitespace_normalisation():
    counts = fresh()
    windows.order_view([(F(0), F(5), "a"), (F(1), F(2), "  two   words  ")], counts)
    assert (counts["subms_dropped"], counts["subms_chars"]) == (1, 9)
