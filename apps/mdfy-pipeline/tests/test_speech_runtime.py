"""Focused regressions for native timing, PCM coverage and checkpoint replay."""

from fractions import Fraction
from os import devnull
from types import SimpleNamespace
from time import monotonic

import pytest

from memory_os.speech import runtime, windows
from memory_os.speech.child import split_native
from memory_os.speech.probe_decode import Clock, Decode, MediaFailure, Probe, RATE
from memory_os.speech.recognizer import Recognition


def test_whisper_padding_cannot_extend_a_segment_past_real_pcm():
    # The native short-input minimum is longer than this 1.94-second PCM clip.
    instance = Recognition.__new__(Recognition)
    instance.clock = Clock(monotonic() + 5)
    pcm = bytes(2 * RATE * 194 // 100)
    with open(devnull, "wb") as writable:
        instance.proc = SimpleNamespace(stdin=writable)
        instance.reply = lambda: [[0, 300, " Quick update. ", []], [300, 320, "padding", []]]
        assert instance.recognize(pcm, Fraction(7)) == [(Fraction(7), Fraction(447, 50), "Quick update.")]


def test_dtw_splits_at_native_alignment_gap_without_changing_text():
    words = [(b" Caf", 10), (b"\xc3", 15), (b"\xa9", 20), (b" opened", 40),
             (b" when", 170), (b" we", 182), (b" arrived", 199), (b".", 220)]
    segment = SimpleNamespace(t0=0, t1=250, text="Café opened when we arrived.")
    native = SimpleNamespace(
        whisper_token_eot=lambda _: 1000,
        whisper_full_n_tokens=lambda *_: len(words),
        whisper_full_get_token_data=lambda _, i, j: SimpleNamespace(id=j, t_dtw=words[j][1]),
        whisper_token_to_bytes=lambda _, token: words[token][0],
    )
    result = split_native([segment], None, native)
    assert result == [[10, 170, " Café opened"], [170, 250, " when we arrived."]]


def test_pcm_partition_preserves_gap_and_small_tail(monkeypatch):
    monkeypatch.setattr(windows, "voice_frames", lambda _: iter(()))
    partition = windows.Partition()
    decode = SimpleNamespace(duration=Fraction(43, 10))
    parts = [
        (Fraction(1), bytes(2 * RATE)),
        (Fraction(3), bytes(2 * RATE)),
    ]
    actual = [
        (w.start, w.end, len(w.pcm), bool(w.voiced))
        for w in partition.windows(iter(parts), decode)
    ]
    assert actual == [
        (0, 1, 0, False), (1, 2, 2 * RATE, False),
        (2, 3, 0, False), (3, 4, 2 * RATE, False),
        (4, Fraction(43, 10), 0, False),
    ]


class Stage:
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


def test_recovery_accepts_crossing_beyond_left_context_only_with_right_pcm(monkeypatch):
    parsed = Probe("audio", "wav", 0, Fraction(0), "sample_clock", Fraction(50), 1, ("test", "test"))
    left = (Fraction(24), Fraction(2699, 100), "A longer phrase")
    right = (Fraction(24), Fraction(28), "A longer phrase")
    later = (Fraction(45), Fraction(48), "Second statement")
    calls = []
    gap = False

    def blocks(self, *_):
        for sample in range(50):
            if not gap or sample != 25:
                self.samples += RATE
                yield Fraction(sample), bytes(2 * RATE)
        self.end = self.duration = Fraction(50)

    def recognize(window, *_):
        calls.append(window.number)
        present = [left] if window.number == 0 else [right, later]
        bounds = (Fraction(0), Fraction(27)) if window.number == 0 else (Fraction(23), Fraction(50))
        return windows.View(window.start, window.end, bounds, present)

    monkeypatch.setattr(Decode, "blocks", blocks)
    monkeypatch.setattr(windows, "voice_frames",
                        lambda pcm: iter(range(0, len(pcm) // 2, windows.FRAME)))
    monkeypatch.setattr(runtime, "recognize", recognize)
    stage = Stage()
    clock = Clock(monotonic() + 10)

    def convert(prefix):
        return runtime.run(None, parsed, "", clock, None, False, "recipe", stage, prefix,
                           lambda *_args, **_fields: None)

    initial = convert([])
    assert stage.rows[0]["segments"] == [["24", "28", "A longer phrase"]]
    assert calls == [0, 1]
    calls.clear()
    assert convert(stage.load()) == initial
    assert calls == []
    calls.clear()
    del stage.rows[1:]
    assert convert(stage.load()) == initial
    assert calls == [0, 1]

    gap = True
    calls.clear()
    with pytest.raises(runtime.InvalidPrefix, match="checkpoint_row|checkpoint_context"):
        convert(stage.load())


def test_reconcile_refuses_inconsistent_crossing_text():
    left = windows.View(Fraction(0), Fraction(25), (Fraction(0), Fraction(27)),
                        [(Fraction(24), Fraction(27), "Allocate budget")])
    right = windows.View(Fraction(25), Fraction(50), (Fraction(23), Fraction(50)),
                         [(Fraction(24), Fraction(29), "Cancel the plan")])
    with pytest.raises(MediaFailure, match="media_recognition_failed"):
        windows.reconcile(left, right)


def test_reconcile_stitches_differently_grouped_phrases_at_shared_words():
    def segment(start, end, literals):
        return windows.AlignedSegment(Fraction(start, 10), Fraction(end, 10),
                                      " ".join("".join(word for _, word in literals).split()),
                                      tuple((Fraction(time, 10), word) for time, word in literals))

    left = windows.View(Fraction(0), Fraction(25), (Fraction(0), Fraction(27)), [
        segment(238, 264, [(238, "The"), (243, " tide"), (248, " crosses"), (252, " the"), (256, " shoal"), (260, " today.")]),
    ])
    right = windows.View(Fraction(25), Fraction(50), (Fraction(23), Fraction(50)), [
        segment(240, 252, [(240, "A"), (244, " high tide"), (249, " crosses")]),
        segment(252, 267, [(252, "the"), (255, " shoal"), (260, " this"), (264, " morning.")]),
        segment(340, 352, [(340, "crosses"), (347, " the shoal")]),
    ])
    owned, suppressed = windows.reconcile(left, right)
    assert suppressed == 1
    assert " ".join(s[2] for s in owned + right.segments) == (
        "The tide crosses the shoal this morning. crosses the shoal")
    assert all(a[1] <= b[0] for a, b in zip(owned + right.segments, (owned + right.segments)[1:]))


def test_reconcile_does_not_treat_different_occurrences_as_one_seam_copy():
    previous = (Fraction(234, 10), Fraction(253, 10), "Check gauge.")
    repeated = windows.AlignedSegment(
        Fraction(251, 10), Fraction(265, 10), "Check gauge.",
        ((Fraction(251, 10), "Check"), (Fraction(255, 10), " gauge.")),
    )
    left = windows.View(Fraction(0), Fraction(25), (Fraction(0), Fraction(27)), [previous], True)
    right = windows.View(Fraction(25), Fraction(50), (Fraction(23), Fraction(50)), [repeated])
    with pytest.raises(MediaFailure, match="media_recognition_failed"):
        windows.reconcile(left, right)


def test_reconcile_keeps_adjacent_phrase_when_matching_view_differs_by_one_tick():
    left_range = (Fraction(1331, 100), Fraction(1512, 100), "A fresh reading at the next buoy.")
    same = (Fraction(1332, 100), Fraction(1511, 100), "A fresh reading at the next buoy.")
    adjacent = (Fraction(1511, 100), Fraction(1734, 100), "Then radio the result.")
    for durable in (False, True):
        left = windows.View(Fraction(0), Fraction(1485, 100), (Fraction(0), Fraction(17)),
                            [left_range], durable)
        right = windows.View(left.end, Fraction(40), (Fraction(13), Fraction(40)), [same, adjacent])
        accepted, suppressed = windows.reconcile(left, right)
        assert suppressed == 1
        assert accepted[0][2] == left_range[2]
        assert right.segments[0][2] == adjacent[2]
        assert accepted[0][1] == right.segments[0][0]
        if durable:
            assert accepted == [left_range]


def test_native_group_is_reaped_when_wait_is_cancelled():
    import sys
    from memory_os.speech.probe_decode import Pipe, guarded, process

    began = monotonic()
    clock = Clock(began + 5, lambda: monotonic() - began >= .05)
    command = guarded([sys.executable, "-B", "-c", "import time; time.sleep(30)"])
    with pytest.raises(MediaFailure, match="media_timeout"):
        with process(command, "test") as proc:
            Pipe(proc.stdout, clock).read(1)
    assert proc.poll() is not None


def test_reconcile_uses_context_copy_before_crossing_to_validate_adjacent_boundary():
    previous = (Fraction(10), Fraction(1254, 100), "The North Pier is closed for repairs.")
    crossing = (Fraction(1254, 100), Fraction(1398, 100), "Use the South Pier for this survey.")
    partial = (Fraction(1137, 100), Fraction(1253, 100), "for repairs.")
    alternate = (Fraction(1253, 100), Fraction(1421, 100), crossing[2])
    for durable in (False, True):
        left = windows.View(Fraction(0), Fraction(1325, 100), (Fraction(948, 100), Fraction(148, 10)),
                            [previous, crossing], durable)
        right = windows.View(left.end, Fraction(40), (Fraction(1125, 100), Fraction(1481, 100)),
                             [partial, alternate])
        accepted, suppressed = windows.reconcile(left, right)
        assert suppressed == 2
        assert not right.segments
        assert [row[2] for row in accepted] == [previous[2], crossing[2]]
        assert accepted[0][1] <= accepted[1][0]
        if durable:
            assert accepted == [previous, crossing]


def test_checkpoint_replays_corrective_read_without_discarding_the_durable_core(monkeypatch):
    parsed = Probe("audio", "wav", 0, Fraction(0), "sample_clock", Fraction(50), 1, ("test", "test"))

    def utterance(start, end, *words):
        anchors = tuple((Fraction(start) + Fraction(i, 4), literal + " ")
                        for i, literal in enumerate(words))
        return windows.AlignedSegment(Fraction(start), Fraction(end), " ".join(words), anchors)

    left = [utterance(20, 22, "Check", "the", "radio."),
            utterance(24, 27, "Competing", "first", "reading.")]
    right = [utterance(24, 27, "Incompatible", "second", "reading."),
             utterance(27, 29, "Return", "to", "port.")]
    independent = [utterance(20, 22, "Check", "the", "radio."),
                   utterance(24, 27, "The", "marker", "is", "blue."),
                   utterance(27, 29, "Return", "to", "port.")]

    def blocks(self, *_):
        for sample in range(50):
            self.samples += RATE
            yield Fraction(sample), bytes(2 * RATE)
        self.end = self.duration = Fraction(50)

    def recognize(window, *_):
        if window.number:
            return windows.View(window.start, window.end, (Fraction(23), Fraction(50)), list(right))
        return windows.View(window.start, window.end, (Fraction(0), Fraction(27)), list(left))

    def bridge(window, *_):
        return windows.View(window.start, window.end, (Fraction(18), Fraction(32)), list(independent))

    monkeypatch.setattr(Decode, "blocks", blocks)
    monkeypatch.setattr(windows, "voice_frames",
                        lambda pcm: iter(range(0, len(pcm) // 2, windows.FRAME)))
    monkeypatch.setattr(runtime, "recognize", recognize)
    monkeypatch.setattr(runtime, "bridge_view", bridge)
    stage = Stage()
    trace = []

    def run(prefix):
        return runtime.run(None, parsed, None, Clock(monotonic() + 5), None,
                           False, "recipe", stage, prefix,
                           lambda _, block, **data: trace.append((block, data)))[1]

    original = run([])
    assert " ".join(s.text for s in original) == "Check the radio. The marker is blue. Return to port."
    stage.rows = stage.rows[:1]
    assert original == run(stage.load())
    assert stage.invalidations == 0
    assert [d["seam_rereads"] for name, d in trace if name == "SPEECH_RECOGNITION_COMPLETED"] == [1, 1]
