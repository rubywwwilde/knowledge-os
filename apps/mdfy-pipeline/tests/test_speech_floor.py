"""SPEC-010 amendment 4: a core never publishes before the previous core's end (AC-18).

Run-level cases go through `test_speech_view_order.converted`: 75 s of voiced audio, seams at 25 and 50, core bounds
(0, 27), (23, 52) and (48, 75), every segment word-less unless a case names words. The stand-in answers by the request's
origin (0, 23 or 48), not by its call number, because a resumed run reads core 1 first. Expected values are written
before the run, in seconds."""

from fractions import Fraction
from types import SimpleNamespace

import pytest

from memory_os.speech import runtime, windows
from memory_os.speech.probe_decode import RATE, MediaFailure
from memory_os.speech.recognizer import Replies
from memory_os.speech.windows import View

from test_speech_recognizer_reply import Stage, completed
from test_speech_view_order import F, converted, published, seg

CORE_BOUNDS = {0: (0, 27000), 1: (23000, 52000), 2: (48000, 75000)}


def by_origin(core0=(), core1=(), core2=()):
    table = {F(0): list(core0), F(23): list(core1), F(48): list(core2)}
    return lambda call, origin, seconds: table[origin]


def floor_run(monkeypatch, core0, core1, core2, **kwargs):
    outcome, stage, trace, calls = converted(monkeypatch, 75, by_origin(core0, core1, core2), **kwargs)
    assert isinstance(outcome, tuple), getattr(outcome, "diagnostic", outcome)
    ready = {data["core"]: data for block, data in trace if block == "SPEECH_CORE_READY"}
    # The partition: seams at 25 and 50, core bounds (0, 27), (23, 52) and (48, 75).
    assert [(ready[n]["end_ms"], ready[n]["context_start_ms"], ready[n]["context_end_ms"]) for n in (0, 1, 2)] == [
        (25000, 0, 27000), (50000, 23000, 52000), (75000, 48000, 75000)]
    assert all(block not in ("SPEECH_SEAM_REREAD", "SPEECH_SEAM_CUT") for block, _ in trace)
    return stage, trace, ready


def by_core(stage):
    return [[(Fraction(a), Fraction(b), text) for a, b, text in row["segments"]] for row in stage.rows]


A = seg(1, 3, "a")


def test_ac18a_the_reviews_repro_the_crossing_segment_of_core_2_starts_at_the_floor(monkeypatch):
    stage, trace, ready = floor_run(monkeypatch, [A], [seg(24, 48.5, "long")], [seg(48.2, 51, "x")])
    assert by_core(stage) == [[(F(1), F(3), "a"), (F(24), F(48.5), "long")], [(F(48.5), F(51), "x")], []]
    assert ready[1]["segments"] == 1
    completed(trace, floor_trimmed=1, floor_ms=300)


def test_ac18b_a_segment_wholly_before_the_floor_is_dropped_and_counted(monkeypatch):
    stage, trace, _ = floor_run(monkeypatch, [A], [seg(24, 51.5, "long")], [seg(49, 51, "x"), seg(53, 55, "w")])
    assert by_core(stage) == [[(F(1), F(3), "a"), (F(24), F(51.5), "long")], [], [(F(53), F(55), "w")]]
    completed(trace, floor_dropped=1, floor_chars=1)


def test_ac18c_a_segment_moved_past_the_core_end_is_handed_to_the_next_core(monkeypatch):
    stage, trace, _ = floor_run(monkeypatch, [A], [seg(24, 51.5, "long")], [seg(49, 53, "x"), seg(54, 56, "w")])
    assert by_core(stage) == [[(F(1), F(3), "a"), (F(24), F(51.5), "long")], [],
                              [(F(51.5), F(53), "x"), (F(54), F(56), "w")]]
    completed(trace, floor_trimmed=1, floor_handed=1, floor_ms=2500)


def test_ac18d_word_times_are_kept_when_every_word_is_at_or_after_the_floor(monkeypatch):
    kept = []
    real = windows.above_floor

    def spy(segments, floor, core_end, counts, **kwargs):
        result = real(segments, floor, core_end, counts, **kwargs)
        kept.append(result[0])
        return result

    monkeypatch.setattr(runtime, "above_floor", spy)
    stage, trace, _ = floor_run(monkeypatch, [A], [seg(24, 48.5, "long")],
                                [seg(48.2, 51, "x y", (48.6, " x"), (49, " y"))])
    assert by_core(stage)[1] == [(F(48.5), F(51), "x y")]
    moved = next(s for core in kept for s in core if s[2] == "x y")
    assert moved.words == ((F(48.6), " x"), (F(49), " y"))
    assert completed(trace, floor_trimmed=1, floor_ms=300)["alignments_dropped"] == 0


def test_ac18d2_a_moved_segment_with_a_word_before_the_floor_becomes_word_less():
    counts = dict.fromkeys((*windows.FLOOR_COUNTS, "alignments_dropped"), 0)
    kept, handed = windows.above_floor([seg(48.2, 51, "x y", (48.2, " x"), (49, " y"))], F(48.5), F(50), counts)
    assert handed == [] and [tuple(s) for s in kept] == [(F(48.5), F(51), "x y")] and kept[0].words == ()
    assert counts["alignments_dropped"] == 1 and counts["floor_trimmed"] == 1


def test_ac18e_a_resumed_run_applies_step_f_at_the_recorded_floor_and_does_not_invalidate(monkeypatch):
    stage, trace, _ = floor_run(monkeypatch, [A], [seg(24, 48.5, "long")], [seg(48.2, 51, "x")])
    clean = [dict(row) for row in stage.rows]
    resumed = Stage()
    resumed.rows = clean[:2]
    outcome, resumed, trace, calls = converted(
        monkeypatch, 75, by_origin([A], [seg(24, 48.5, "long")], [seg(48.2, 51, "x")]), stage=resumed)
    assert isinstance(outcome, tuple), getattr(outcome, "diagnostic", outcome)
    assert [block for block, _ in trace if block == "SPEECH_CHECKPOINT_INVALIDATED"] == []
    assert resumed.invalidations == 0 and [origin for _, origin, _ in calls] == [F(23), F(48)]
    assert resumed.rows == clean
    assert [(s.start_ms, s.end_ms, s.text) for s in outcome[1]] == [
        (1000, 3000, "a"), (24000, 48500, "long"), (48500, 51000, "x")]
    # The resumed run repeats step F without adding its counts.
    completed(trace)


def test_ac18e2_without_the_floor_a_resumed_comparison_would_see_the_unmoved_segment():
    # The unmoved recomputed segment [48.2, 51) differs from the saved row's [48.5, 51): step F is what makes them equal.
    kept, handed = windows.above_floor([(F(48.2), F(51), "x")], F(48.5), F(50), dict.fromkeys(windows.FLOOR_COUNTS, 0))
    assert kept == [(F(48.5), F(51), "x")] and handed == []


def test_ac18f_check_resolution_tests_the_order_it_is_given_and_partition_join_sorts():
    with pytest.raises(MediaFailure) as raised:
        windows.check_resolution([(F(5), F(7), "b"), (F(0), F(3), "a")], [], F(10))
    assert raised.value.diagnostic == "seam_conflict"
    left, right = View(F(0), F(10), (F(0), F(12)), []), View(F(10), F(20), (F(8), F(20)), [])
    owned, suppressed = windows.partition_join(left, right, [(F(5), F(7), "b"), (F(0), F(3), "a")])
    assert owned == [(F(0), F(3), "a"), (F(5), F(7), "b")] and suppressed == 1
    windows.check_resolution(owned, [], F(10))


def test_ac18g_an_unstubbed_run_asserts_the_nine_counts_at_zero(monkeypatch):
    stage, trace, _ = floor_run(monkeypatch, [A], [seg(30, 32, "b")], [seg(55, 57, "c")])
    completed(trace)
    with pytest.raises(AssertionError):
        completed(trace, floor_trimmed=1)


def test_ac18h_a_resolution_whose_internal_list_is_out_of_order_still_reconciles():
    left = View(F(25), F(50), (F(23), F(52)), [(F(48.4), F(48.6), "zeta"), (F(48.7), F(49.2), "eta")])
    right = View(F(50), F(75), (F(48), F(75)), [(F(48.44), F(50.5), "zeta"), (F(51), F(53), "w")])
    owned, suppressed = windows.reconcile_segments(left, right)
    assert owned == [(F(48.4), F(48.6), "zeta"), (F(48.7), F(49.2), "eta")] and suppressed == 1
    assert right.segments == [(F(51), F(53), "w")]
    # The list the function builds ends ["eta", "zeta"]: checked as it stands, R-2 as first written would have refused it.
    with pytest.raises(MediaFailure):
        windows.check_resolution([(F(48.7), F(49.2), "eta"), (F(48.4), F(48.6), "zeta")], right.segments, F(50))


# ---- the fix round after the reviews of build 24 (S-1, S-3, S-4, R-2, R-4) -------------------------------------


def zero_counts():
    return dict.fromkeys((*windows.FLOOR_COUNTS, "alignments_dropped"), 0)


def test_s4_a_segment_starting_exactly_at_the_floor_is_kept_as_it_is():
    counts = zero_counts()
    kept, handed = windows.above_floor([(F(48.5), F(51), "x")], F(48.5), F(50), counts)
    assert kept == [(F(48.5), F(51), "x")] and handed == [] and counts == zero_counts()


def test_s4_a_segment_ending_exactly_at_the_floor_is_dropped_with_no_trim_counted():
    counts = zero_counts()
    kept, handed = windows.above_floor([(F(47), F(48.5), "ab cd")], F(48.5), F(50), counts)
    assert kept == [] and handed == []
    assert counts == {**zero_counts(), "floor_dropped": 1, "floor_chars": 5}


def test_s1_in_the_final_core_a_segment_that_would_be_handed_is_only_dropped():
    counts = zero_counts()
    kept, handed = windows.above_floor([(F(48), F(60), "abc")], F(55), F(50), counts, final=True)
    assert kept == [] and handed == []
    assert counts == {**zero_counts(), "floor_dropped": 1, "floor_chars": 3}
    # Not the last core: the same segment is handed over and counted as trimmed and handed, never as dropped.
    counts = zero_counts()
    kept, handed = windows.above_floor([(F(48), F(60), "abc")], F(55), F(50), counts)
    assert kept == [] and handed == [(F(55), F(60), "abc")]
    assert counts == {**zero_counts(), "floor_trimmed": 1, "floor_handed": 1, "floor_ms": 7000}


def test_s1_commit_of_the_final_core_counts_a_floor_drop_once(monkeypatch):
    # Through the run: core 2 is the final core, and its only owned segment lies wholly before the floor.
    stage, trace, _ = floor_run(monkeypatch, [A], [seg(24, 51.5, "long")], [seg(49, 51, "x")])
    assert by_core(stage)[2] == []
    completed(trace, floor_dropped=1, floor_chars=1)


def test_s3_a_sub_millisecond_move_is_not_a_trim():
    counts = zero_counts()
    start = F(48.5) - Fraction(1, 4000)
    kept, _ = windows.above_floor([(start, F(51), "x")], F(48.5), F(50), counts)
    assert kept == [(F(48.5), F(51), "x")] and counts == zero_counts()


def test_s4_a_handed_segment_goes_into_an_empty_right_view(monkeypatch):
    stage, trace, _ = floor_run(monkeypatch, [A], [seg(24, 51.5, "long")], [seg(49, 53, "x")])
    assert by_core(stage) == [[(F(1), F(3), "a"), (F(24), F(51.5), "long")], [], [(F(51.5), F(53), "x")]]
    completed(trace, floor_trimmed=1, floor_handed=1, floor_ms=2500)


def test_ac18i_a_re_read_segment_wholly_before_the_floor_is_dropped_through_the_real_bridge_join(monkeypatch):
    # Path A (AC-18 (i)): seam 50, a re-read "r" [44.3, 45.44) under the floor 49.06 set by the previous core.
    left = View(F(25), F(50), (F(23), F(52)), [])
    right = View(F(50), F(75), (F(48), F(75)), [(F(54), F(56), "w")])
    # Every frame of the 14 s bridge PCM is voiced except frames 34-49 and 334-349: [44.02, 44.5) and [53.02, 53.5).
    monkeypatch.setattr(runtime, "voice_frames", lambda pcm: iter(
        offset for offset in range(0, len(pcm) // 2, windows.FRAME)
        if not 34 <= offset // windows.FRAME < 50 and not 334 <= offset // windows.FRAME < 350))
    window = windows.Window(2, F(50), F(75), F(50), memoryview(bytes(2 * RATE * 25)), (), "")
    left_pcm = (F(43), bytes(2 * RATE * 7))

    def recognize(pcm, origin):
        reply = Replies()
        reply.extend([seg(44.3, 45.44, "r")])
        return reply

    child = SimpleNamespace(recognize=recognize)
    counts = {"recognition_calls": 0, "max_asr_input_bytes": 0, "vad_suppressed": 0,
              **dict.fromkeys(runtime.COUNTS, 0), **dict.fromkeys(windows.ORDER_COUNTS, 0)}
    bridge = runtime.bridge_view(window, left_pcm, lambda: child, counts)
    owned, _ = windows.reconcile_bridge(left, right, bridge)
    assert [tuple(x) for x in owned] == [(F(44.3), F(45.44), "r")]
    assert [tuple(x) for x in right.segments] == [(F(54), F(56), "w")]
    counts = zero_counts()
    kept, handed = windows.above_floor(owned, F(49.06), F(50), counts)
    assert kept == [] and handed == [] and counts == {**zero_counts(), "floor_dropped": 1, "floor_chars": 1}


def test_ac18j_a_floor_set_two_cores_back_drops_a_crossing_segment_of_core_2(monkeypatch):
    # Path B: core 0 publishes "long" up to 51.3; core 1 owns nothing but the crossing "x" [50.2, 51), wholly before it.
    stage, trace, _ = floor_run(monkeypatch, [A], [seg(24.5, 51.3, "long")], [seg(50.2, 51, "x"), seg(53, 55, "w")])
    assert by_core(stage) == [[(F(1), F(3), "a"), (F(24.5), F(51.3), "long")], [], [(F(53), F(55), "w")]]
    completed(trace, floor_dropped=1, floor_chars=1)


def test_ac18k_a_resumed_run_after_a_hand_over_restores_the_rows_of_c_and_does_not_invalidate(monkeypatch):
    views = ([A], [seg(24, 51.5, "long")], [seg(49, 53, "x"), seg(54, 56, "w")])
    stage, _, _ = floor_run(monkeypatch, *views)
    clean = [dict(row) for row in stage.rows]
    resumed = Stage()
    resumed.rows = clean[:2]
    outcome, resumed, trace, calls = converted(monkeypatch, 75, by_origin(*views), stage=resumed)
    assert isinstance(outcome, tuple), getattr(outcome, "diagnostic", outcome)
    assert [block for block, _ in trace if block == "SPEECH_CHECKPOINT_INVALIDATED"] == []
    assert resumed.invalidations == 0 and [origin for _, origin, _ in calls] == [F(23), F(48)]
    assert resumed.rows == clean
    completed(trace)


def test_r4_the_harness_sees_an_invalidation_and_reruns_from_nothing(monkeypatch):
    stage, _, _ = floor_run(monkeypatch, [A], [seg(24, 48.5, "long")], [seg(48.2, 51, "x")])
    broken = Stage()
    broken.rows = [{**stage.rows[0], "row_sha256": "0" * 64}]
    outcome, broken, trace, _ = converted(monkeypatch, 75, by_origin([A], [seg(24, 48.5, "long")], [seg(48.2, 51, "x")]),
                                          stage=broken)
    assert isinstance(outcome, tuple) and broken.invalidations == 1
    assert [d["reason"] for b, d in trace if b == "SPEECH_CHECKPOINT_INVALIDATED"] == ["checkpoint_row"]
