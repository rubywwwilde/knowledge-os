"""SPEC-010 amendment 1: a seam that neither the two views nor the seam re-read reconcile is cut by word times.

AC-8 (the cut and its cases), AC-9 (what is not a reading disagreement still fails) and AC-10 (a cut seam is
durable and resumes). Every test drives `runtime.run` or `runtime.transcribe` in the test process over invented
PCM: stand-ins return constructed native views (`AlignedSegment`s with word anchors, or plain tuples where a case
says so), and a stand-in bridge view carries `voiced` spans that cover its whole overlap with both views, so that
`join_with_quiet` finds no quiet gap and a case meant to reach the cut does reach it."""

from contextlib import contextmanager
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from time import monotonic
import threading
import traceback

import pytest

from memory_os import door_steps
from memory_os.door_store import DoorStore
from memory_os.speech import runtime, windows
from memory_os.speech.probe_decode import Clock, Decode, MediaFailure, Probe
from memory_os.speech.windows import AlignedSegment

from test_speech_runtime import Stage


def F(value):
    return Fraction(str(value))


def aligned(start, end, *words):
    """A native segment with word anchors; `words` are `(time, literal)`."""
    return AlignedSegment(F(start), F(end), " ".join(word for _, word in words),
                          tuple((F(time), word + " ") for time, word in words))


def plain(start, end, text):
    """A word-less segment: a plain tuple."""
    return F(start), F(end), text


# The same in every case: an earlier line with words, and a later line in the right core.
EARLIER = aligned(19, 21, (19, "Check"), (19.5, "the"), (20, "radio."))
LATER = plain(35, 37, "Later line")
S = 25
LEFT_BOUNDS, RIGHT_BOUNDS = (F(0), F(27)), (F(23), F(50))
EARLIER_ROW = ("19", "21", "Check the radio.")
LATER_ROW = ("35", "37", "Later line")


class Case:
    def __init__(self, left, right, expected, *, split, whole, suppressed, sms, rms=0, tail=True, site=None):
        self.left, self.right, self.tail = left, right, tail
        self.expected = [EARLIER_ROW, *expected, *([LATER_ROW] if tail else [])]
        self.split, self.whole, self.suppressed, self.site = split, whole, suppressed, site
        # Amendment 2: `suppressed_ms` and `repeated_ms`, worked out by hand for each case before the run.
        self.sms, self.rms = sms, rms

    def views(self):
        return {0: (LEFT_BOUNDS, [EARLIER, *self.left]),
                1: (RIGHT_BOUNDS, [*self.right, *([LATER] if self.tail else [])])}


CASES = {
    # (a) a left crossing segment with words on both sides of S, and the right view's reading of the same phrase.
    "a_words_on_both_sides": Case(
        [aligned(23, 26.5, (23, "Seal"), (23.8, "the"), (24.6, "north"), (25.4, "gate"), (26, "today."))],
        [aligned(24, 28, (24, "Shut"), (24.9, "that"), (25.2, "gate"), (26, "now."))],
        [("23", "25", "Seal the north"), ("25.2", "28", "gate now.")], split=2, whole=0, suppressed=0, sms=200),
    # (b) a right segment that starts before S with words after it; the left view's segment ends before S.
    "b_right_starts_before_the_seam": Case(
        [aligned(22, 24.5, (22, "Seal"), (23, "the"), (24, "gate."))],
        [aligned(24, 28, (24, "Shut"), (24.4, "that"), (25.5, "gate"), (26.2, "now."))],
        [("22", "24.5", "Seal the gate."), ("25.5", "28", "gate now.")], split=1, whole=0, suppressed=0, sms=1000),
    # (c1) a word-less left crossing segment; the right view has one segment with words that overlaps it and a
    # word-less one that starts after S and overlaps it, with more context: the left segment is dropped.
    "c1_wordless_left_has_less_context": Case(
        [plain(23.5, 26, "Open the hatch")],
        [aligned(24, 25.2, (24, "Shut"), (24.6, "that"), (25.1, "gate.")), plain(25.4, 28, "Close the valve now")],
        [("25.1", "25.2", "gate."), ("25.4", "28", "Close the valve now")], split=1, whole=0, suppressed=1, sms=1800),
    # (c2) *[Amendment 2, R-2]* the same, but the word-less right segment ends within 0.2 s of the right view's bounds
    # end: the left segment has more context and is kept whole. The right one has 23.9 s uncovered, so it is kept too,
    # with its start moved to 26; the right segment with words ends before B = 26 and is dropped.
    "c2_wordless_left_has_more_context": Case(
        [plain(23.5, 26, "Open the hatch")],
        [aligned(24, 25.2, (24, "Shut"), (24.6, "that"), (25.1, "gate.")), plain(25.4, 49.9, "Close the valve now")],
        [("23.5", "26", "Open the hatch"), ("26", "49.9", "Close the valve now")],
        split=0, whole=1, suppressed=1, sms=0, rms=600, tail=False),
    # (d) a word at exactly S belongs to the right.
    "d_word_at_the_seam": Case(
        [aligned(23, 26.5, (23, "Seal"), (24, "the"), (25, "north"), (25.8, "gate."))],
        [aligned(24, 28, (24, "Shut"), (24.7, "that"), (25, "wall"), (26, "now."))],
        [("23", "25", "Seal the"), ("25", "28", "wall now.")], split=2, whole=0, suppressed=0, sms=0),
    # (e) a crossing segment with words, none of them before S: the left one is dropped, the right one trimmed.
    "e_no_word_before_the_seam": Case(
        [aligned(24.5, 26.5, (25.2, "north"), (25.9, "gate."))],
        [aligned(24, 28, (25.2, "that"), (26, "valve."))],
        [("25.2", "28", "that valve.")], split=1, whole=0, suppressed=1, sms=1200),
    # (f) a word-less right crossing segment, with no left crossing segment: core 0 publishes it whole.
    "f_wordless_right_crossing": Case(
        [aligned(22, 24.8, (22, "Seal"), (23, "the"), (24, "gate."))],
        [plain(24, 26.5, "Close the valve now")],
        [("22", "24", "Seal the"), ("24", "26.5", "Close the valve now")], split=1, whole=1, suppressed=0, sms=0),
    # (g) the same, beside a left crossing segment that has words.
    "g_wordless_right_beside_left_words": Case(
        [aligned(23, 26, (23, "Seal"), (23.8, "the"), (24.6, "gate"), (25.4, "today."))],
        [plain(24, 26.5, "Close the valve now")],
        [("23", "24", "Seal the"), ("24", "26.5", "Close the valve now")], split=1, whole=1, suppressed=0, sms=0),
    # (h) a word-less left and a word-less right crossing segment: exactly the one with more context is published.
    "h1_left_has_more_context": Case(
        [plain(23, 25.5, "Open the hatch")], [plain(24, 26.5, "Close the valve now")],
        [("23", "25.5", "Open the hatch")], split=0, whole=1, suppressed=1, sms=1000),
    "h2_right_has_more_context": Case(
        [plain(23.5, 26, "Open the hatch")], [plain(24.5, 26.5, "Close the valve now")],
        [("24.5", "26.5", "Close the valve now")], split=0, whole=1, suppressed=1, sms=1000),
    "h3_a_tie_goes_to_the_left": Case(
        [plain(23.5, 26, "Open the hatch")], [plain(24, 26.5, "Close the valve now")],
        [("23.5", "26", "Open the hatch")], split=0, whole=1, suppressed=1, sms=500),
    # (i) a left crossing segment that is a plain tuple, beside a right segment with words.
    "i_plain_tuple_left": Case(
        [plain(23.5, 26, "Open the hatch")],
        [aligned(24, 28, (24, "Shut"), (24.9, "that"), (25.6, "valve"), (26.4, "now."))],
        [("23.5", "26", "Open the hatch"), ("26.4", "28", "now.")], split=1, whole=1, suppressed=0, sms=400),
    # (j) a chain: L [S-0.5, S+1.0) score 1.0, R1 [S-1.5, S+0.3) score 0.5, R2 [S+0.5, S+3.0) score 2.5, all word-less.
    # R2 and R1 are kept, L is dropped: core 0 publishes R1 whole, the left side is cut at S-1.5, R2 stays right.
    "j_chain": Case(
        [aligned(21, 24.4, (21, "Seal"), (22, "the"), (23, "gate"), (23.8, "today.")),
         plain(24.5, 26, "Open the hatch")],
        [plain(23.5, 25.3, "Shut that"), plain(25.5, 28, "Close the valve now")],
        [("21", "23.5", "Seal the gate"), ("23.5", "25.3", "Shut that"), ("25.5", "28", "Close the valve now")],
        split=1, whole=1, suppressed=1, sms=200),
    # The first-detection sites of `reconcile_segments`.
    "site_no_match": Case(
        [plain(24, 26, "Check gauge now")], [plain(24.5, 27, "Read the dial")],
        [("24.5", "27", "Read the dial")], split=0, whole=1, suppressed=1, sms=500, site=("matches", 0)),
    "site_two_matches": Case(
        [plain(24, 26, "the old tide")], [plain(24, 25.5, "the old"), plain(25.5, 27, "old tide")],
        [("24", "25.5", "the old"), ("25.5", "27", "old tide")], split=0, whole=1, suppressed=1,
        sms=0, site=("matches", 2)),
    "site_neighbour_not_adjacent": Case(
        [plain(24, 26, "Check gauge now")],
        [plain(24, 25.9, "Check gauge now"), aligned(25.9, 27, (25.9, "Other"), (26.5, "text"))],
        [("24", "26", "Check gauge now"), ("26.5", "27", "text")], split=1, whole=1, suppressed=1,
        sms=500, site=("neighbour", None)),
    "site_crossing_overlaps_owned": Case(
        [plain(21, 23, "Alpha beta gamma")],
        [aligned(22.5, 26.5, (22.5, "Delta"), (24, "epsilon"), (25.5, "zeta"))],
        [("21", "23", "Alpha beta gamma"), ("25.5", "26.5", "zeta")], split=1, whole=0, suppressed=0,
        sms=2500, site=("crossing", None)),
    # Amendment 2. (k) a long word-less right crossing segment is repeated, not dropped: 19 s of it are uncovered.
    "k_long_wordless_right_is_repeated": Case(
        [plain(23.5, 26, "Open the hatch")], [plain(24, 45, "Close the valve now")],
        [("23.5", "26", "Open the hatch"), ("26", "45", "Close the valve now")],
        split=0, whole=1, suppressed=0, sms=0, rms=2000, tail=False),
    # (l) the right segment, kept first for its score, starts at 26 after the move, past its end: it is dropped.
    "l_empty_after_the_move": Case(
        [plain(21.5, 26, "Open the hatch")], [plain(24.2, 25.5, "Close the valve")],
        [("21.5", "26", "Open the hatch")], split=0, whole=1, suppressed=1, sms=0, rms=0),
    # (m) exactly 2.0 s of the left segment are uncovered: it is dropped.
    "m_exactly_the_threshold": Case(
        [plain(23, 26, "Open the hatch")], [plain(25, 28, "Close the valve now")],
        [("25", "28", "Close the valve now")], split=0, whole=0, suppressed=1, sms=2000),
    # (m') 2.1 s are uncovered: both are kept, and the right segment starts at 26.
    "m2_above_the_threshold": Case(
        [plain(22.9, 26, "Open the hatch")], [plain(25, 28, "Close the valve now")],
        [("22.9", "26", "Open the hatch"), ("26", "28", "Close the valve now")],
        split=0, whole=1, suppressed=0, sms=0, rms=1000),
    # (n) P from a moved right start: the right segment still starts before S, so core 0 publishes it, and the left
    # segment with words starts at or after P = 24.5 and is dropped, its interval inside the right segment's own.
    "n_cut_point_from_a_moved_start": Case(
        [plain(23, 24.5, "Open the hatch"), aligned(24.6, 25.8, (24.6, "Hold"), (25.2, "fast"))],
        [plain(24, 28, "Close the valve now")],
        [("23", "24.5", "Open the hatch"), ("24.5", "28", "Close the valve now")],
        split=0, whole=1, suppressed=1, sms=0, rms=500, tail=False),
}
MARKERS = {"elif len(matches) == 1": "matches", "candidate[1] != neighbor[0]": "neighbour",
           "any(overlaps(segment, other) for other in owned)": "crossing"}


def site_of(left, right):
    """Which raise of `reconcile_segments` fires first, read from the source line that guards it."""
    try:
        windows.reconcile_segments(windows.View(F(0), F(S), LEFT_BOUNDS, list(left)),
                                   windows.View(F(S), F(50), RIGHT_BOUNDS, list(right)))
    except MediaFailure as error:
        frame = traceback.extract_tb(error.__traceback__)[-1]
        assert frame.name == "reconcile_segments"
        lines = Path(windows.__file__).read_text(encoding="utf-8").splitlines()
        for number in range(frame.lineno - 1, frame.lineno - 8, -1):
            for marker, name in MARKERS.items():
                if marker in lines[number]:
                    return name
    return None


class Rig:
    """Stand-ins over invented PCM: the views the recognizer returns, the bridge read, the decoded pieces."""

    def __init__(self, monkeypatch, tmp_path, views, *, bridge=(), pieces=((0, 50),), duration=50,
                 real_bridge=False):
        self.views, self.bridge_segments, self.stage, self.trace_log = views, list(bridge), Stage(), []
        self.parsed = Probe("audio", "wav", 0, Fraction(0), "sample_clock", Fraction(duration), 1, ("test", "test"))
        self.path = tmp_path / "invented.wav"
        self.path.write_bytes(b"an invented source for the seam tests")
        self.digest = sha256(self.path.read_bytes()).hexdigest()

        def blocks(decoded, *_):
            for first, last in pieces:
                for sample in range(first, last):
                    decoded.samples += runtime.RATE
                    yield Fraction(sample), bytes(2 * runtime.RATE)
            decoded.end = decoded.duration = Fraction(duration)

        def recognize(window, *_):
            bounds, segments = self.views.get(window.number, ((window.start, window.end), []))
            return windows.View(window.start, window.end, bounds, list(segments))

        def bridge_view(window, *_):
            return windows.View(window.start, window.end, (F(18), F(32)), list(self.bridge_segments),
                                voiced=((F(18), F(32)),))

        monkeypatch.setattr(Decode, "blocks", blocks)
        monkeypatch.setattr(windows, "voice_frames", lambda pcm: iter(range(0, len(pcm) // 2, windows.FRAME)))
        monkeypatch.setattr(runtime, "recognize", recognize)
        if not real_bridge:
            monkeypatch.setattr(runtime, "bridge_view", bridge_view)
        monkeypatch.setattr(runtime, "check_model", lambda clock: "model")
        monkeypatch.setattr(runtime, "use_gpu", lambda: False)
        monkeypatch.setattr(runtime, "tool_prefix", lambda: ("ffprobe", "ffmpeg"))
        monkeypatch.setattr(runtime, "probe", lambda *_: self.parsed)

    def trace(self, importance, block, **fields):
        self.trace_log.append((block, fields))

    def events(self, block):
        return [fields for name, fields in self.trace_log if name == block]

    def run(self, prefix=()):
        return runtime.run(None, self.parsed, None, Clock(monotonic() + 30), None, False, "recipe",
                           self.stage, list(prefix), self.trace)

    def transcribe(self):
        return runtime.transcribe(str(self.path), self.digest, self.stage, self.trace)

    def published(self):
        return [(Fraction(a), Fraction(b), text) for row in self.stage.rows for a, b, text in row["segments"]]


def own_text(text, candidates):
    """A published text is a whole view segment or a run of its own words."""
    for segment in candidates:
        if segment[2] == text:
            return True
        literals = [literal for _, literal in getattr(segment, "words", ())]
        for i in range(len(literals)):
            for j in range(i + 1, len(literals) + 1):
                if " ".join("".join(literals[i:j]).split()) == text:
                    return True
    return False


@pytest.mark.parametrize("bridge", ["left_bridge_fails", "bridge_right_fails"])
@pytest.mark.parametrize("name", CASES)
def test_ac8_an_irreconcilable_seam_is_cut_by_word_times(name, bridge, monkeypatch, tmp_path):
    case = CASES[name]
    views = case.views()
    left, right = views[0][1], views[1][1]
    # The case is a real conflict: the views and the phrase join refuse it, at the site the case names.
    with pytest.raises(MediaFailure, match="media_recognition_failed"):
        windows.reconcile(windows.View(F(0), F(S), LEFT_BOUNDS, list(left)),
                          windows.View(F(S), F(50), RIGHT_BOUNDS, list(right)))
    if case.site:
        assert site_of(left, right) == case.site[0]
        if case.site[1] is not None:
            subject = next(s for s in left if s is not EARLIER)
            assert len([s for s in right if windows.overlaps(s, subject)
                        and windows.contains_text(subject, s)]) == case.site[1]
    # The bridge read agrees with the left view on the earlier line only, so the left-bridge join succeeds or
    # fails, and in both modes the bridge-right join cannot.
    rig = Rig(monkeypatch, tmp_path, views, bridge=[EARLIER] if bridge == "bridge_right_fails" else [])
    joins = []
    real_join = windows.join_with_quiet

    def spy(*args, **kwargs):
        try:
            joined = real_join(*args, **kwargs)
        except MediaFailure:
            joins.append("failed")
            raise
        joins.append("joined")
        return joined

    monkeypatch.setattr(windows, "join_with_quiet", spy)
    info, segments = rig.run()
    assert joins == (["failed"] if bridge == "left_bridge_fails" else ["joined", "failed"])
    # The published segments, text and Fraction times, are the list written in the case before the run.
    expected = [(F(a), F(b), text) for a, b, text in case.expected]
    assert rig.published() == expected
    assert [(s.start_ms, s.end_ms, s.text) for s in segments] == [
        (runtime.ms(a), runtime.ms(b), text) for a, b, text in expected]
    # Every text is a whole view segment or a run of its own words; the intervals are half-open and in order.
    candidates = [*left, *right, *rig.bridge_segments]
    assert all(own_text(text, candidates) for _, _, text in expected)
    assert all(a < b <= 50 for a, b, _ in expected)
    assert all(x[1] <= y[0] for x, y in zip(expected, expected[1:]))
    assert info.seam_cuts == (25000,)
    # The trace: the re-read, the cut with its counts, then core 0 ready and committed.
    names = [name for name, _ in rig.trace_log]
    assert names.index("SPEECH_SEAM_REREAD") < names.index("SPEECH_SEAM_CUT") < names.index("SPEECH_CORE_READY")
    assert names.index("SPEECH_CORE_READY") < names.index("SPEECH_CHECKPOINT_COMMITTED")
    core0 = sum(1 for a, _, _ in expected if a < S)
    cut = {"core": 0, "end_ms": 25000, "segments": core0, "cut_split": case.split, "cut_kept_whole": case.whole,
           "suppressed": case.suppressed, "suppressed_ms": case.sms, "repeated_ms": case.rms, "recovered": False}
    assert rig.events("SPEECH_SEAM_CUT") == [cut]
    assert rig.events("SPEECH_CORE_READY")[0]["suppressed"] == case.suppressed
    assert rig.events("SPEECH_RECOGNITION_COMPLETED")[0]["seam_cuts"] == 1
    assert rig.events("SPEECH_RECOGNITION_COMPLETED")[0]["seam_rereads"] == 1
    assert rig.stage.rows[0]["seam_cut"] is True and "seam_cut" not in rig.stage.rows[1]


def test_ac8_cut_seam_takes_each_covered_failure_and_no_other(monkeypatch, tmp_path):
    case = CASES["a_words_on_both_sides"]
    rig = Rig(monkeypatch, tmp_path, case.views())

    def refuse(reason, stage, diagnostic):
        def bridge(window, *_):
            raise MediaFailure(reason, stage, diagnostic)
        return bridge

    for failure in (("media_recognition_failed", "windows", "seam_geometry"),
                    ("media_recognition_failed", "recognizer", "seam_conflict"),
                    ("media_timeout", "windows", "seam_conflict")):
        monkeypatch.setattr(runtime, "bridge_view", refuse(*failure))
        with pytest.raises(MediaFailure) as raised:
            rig.run()
        assert (raised.value.reason, raised.value.stage, raised.value.diagnostic) == failure
        assert rig.events("SPEECH_SEAM_CUT") == [] and rig.stage.rows == []


# ---- AC-9: what is not a reading disagreement still fails -------------------------------------------------


def conflicting_views():
    return {0: ((F(0), F(27)), [plain(24, 25.8, "Shut the gate")]),
            1: ((F(23), F(50)), [plain(24.5, 26, "Open the gate")])}


def test_ac9a_a_seam_beside_a_decoded_gap_fails_as_seam_geometry(monkeypatch, tmp_path):
    # PCM over [0, 25) and [26, 50): core 1 is the decoded gap, and the real `bridge_view` finds no right PCM.
    views = {0: conflicting_views()[0], 1: ((F(25), F(26)), [plain(24.5, 26, "Open the gate")])}
    rig = Rig(monkeypatch, tmp_path, views, pieces=((0, 25), (26, 50)), real_bridge=True)
    with pytest.raises(MediaFailure) as raised:
        rig.run()
    assert (raised.value.reason, raised.value.stage, raised.value.diagnostic) == (
        "media_recognition_failed", "windows", "seam_geometry")
    assert rig.events("SPEECH_SEAM_CUT") == [] and rig.stage.rows == []


@contextmanager
def refusing_recognizer(reason, stage, diagnostic):
    class Child:
        def recognize(self, pcm, start):
            raise MediaFailure(reason, stage, diagnostic)
    yield Child()


@pytest.mark.parametrize("failure", [("media_recognition_failed", "recognizer", "reply_invalid"),
                                     ("media_timeout", "recognizer", "model_timeout")])
def test_ac9bc_a_failed_bridge_read_raises_its_own_reason_and_stage(failure, monkeypatch, tmp_path):
    rig = Rig(monkeypatch, tmp_path, conflicting_views(), real_bridge=True)
    monkeypatch.setattr(runtime, "start_recognition", lambda *_: refusing_recognizer(*failure))
    with pytest.raises(MediaFailure) as raised:
        rig.run()
    assert (raised.value.reason, raised.value.stage, raised.value.diagnostic) == failure
    assert rig.events("SPEECH_SEAM_CUT") == [] and rig.stage.rows == []


def test_ac9a_door_run_a_geometry_failure_after_a_committed_core(monkeypatch, tmp_path):
    # A 75 s fixture decodes PCM over [0, 50) and [60, 75). Cores 0 and 1 end at 50 s, and the stand-in views
    # conflict at the seam between core 1 and the window beside the gap, so core 0's row is committed first.
    views = {0: ((F(0), F(27)), [EARLIER]),
             1: ((F(23), F(50)), [plain(26, 28, "Ok one"), plain(49, 50.5, "Wait for it")]),
             2: ((F(50), F(60)), [plain(49.5, 51, "Hold on now")])}
    rig = Rig(monkeypatch, tmp_path, views, pieces=((0, 50), (60, 75)), duration=75, real_bridge=True)
    (tmp_path / "store").mkdir()
    store = DoorStore(tmp_path / "store")
    try:
        _, item_id, _, _ = store.receive(str(rig.path), rig.digest, "media")
        item = store.item(item_id)
        store.started(item, "unit")
        checkpoints = store.fenced_checkpoints(item, "unit", threading.Condition())
        rows_at_failure = []

        def trace(importance, block, **fields):
            rig.trace(importance, block, **fields)
            if block == "MEDIA_BOUNDARY_FAILED":
                rows_at_failure.append(store.db.execute("SELECT core FROM speech_checkpoints").fetchall())

        result = door_steps._speech_convert(item, trace, checkpoints, None, None)
        assert (result.outcome, result.reason) == ("failed", "media_recognition_failed")
        assert [[row[0] for row in rows] for rows in rows_at_failure] == [[0]]
        assert [f for f in rig.events("MEDIA_BOUNDARY_FAILED")] == [
            {"stage": "windows", "reason": "media_recognition_failed", "error_class": "seam_geometry"}]
        assert rig.events("SPEECH_SEAM_CUT") == []
        store.finish(item, "unit", result.outcome, result.reason, result.route, None, 7)
        assert store.item(item_id)["note"] is None
        assert store.db.execute("SELECT count(*) FROM speech_checkpoints").fetchone()[0] == 0
    finally:
        store.close()


# ---- AC-10: a cut seam is durable and resumes to the same note --------------------------------------------


def reconciling_views():
    phrase = plain(23.5, 26, "Open the hatch")
    return {0: (LEFT_BOUNDS, [EARLIER, phrase]), 1: (RIGHT_BOUNDS, [phrase, LATER])}


def resealed(row, **changes):
    """A stored row with its keys changed and `row_sha256` computed over the changed row."""
    row = {key: value for key, value in row.items() if key != "row_sha256"} | changes
    return {**row, "row_sha256": runtime.canonical_hash(row)}


def invalidations(rig):
    return [fields["reason"] for fields in rig.events("SPEECH_CHECKPOINT_INVALIDATED")]


@pytest.fixture
def cut_run(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, tmp_path, CASES["a_words_on_both_sides"].views())
    clean = rig.transcribe()
    rig.rows = [dict(row) for row in rig.stage.rows]
    rig.clean = clean
    return rig


def test_ac10_clean_run_commits_the_cut_on_core_zero_only(cut_run):
    rig = cut_run
    assert rig.rows[0]["seam_cut"] is True and "seam_cut" not in rig.rows[1]
    assert rig.clean[0].seam_cuts == (25000,)
    assert [f["recovered"] for f in rig.events("SPEECH_SEAM_CUT")] == [False]
    assert rig.events("SPEECH_RECOGNITION_COMPLETED")[0]["seam_cuts"] == 1


def test_ac10_resume_from_a_cut_prefix_recomputes_the_cut_and_lists_it_once(cut_run):
    rig = cut_run
    rig.stage.rows, rig.trace_log = [rig.rows[0]], []
    assert rig.transcribe() == rig.clean
    assert rig.events("SPEECH_CHECKPOINT_RESTORED")[0]["seam_cuts"] == 1
    assert [f["recovered"] for f in rig.events("SPEECH_SEAM_CUT")] == [True]
    names = [name for name, _ in rig.trace_log]
    assert names.index("SPEECH_RESUME_CONTEXT") < names.index("SPEECH_SEAM_CUT")
    assert invalidations(rig) == [] and rig.stage.invalidations == 0
    assert rig.stage.rows == rig.rows
    assert rig.clean[0].seam_cuts == (25000,) and rig.events("SPEECH_RECOGNITION_COMPLETED")[0]["seam_cuts"] == 1


def test_ac10_a_cut_that_now_reconciles_invalidates_the_prefix_once_then_runs_cleanly(cut_run):
    rig = cut_run
    rig.stage.rows, rig.trace_log, rig.views = [rig.rows[0]], [], reconciling_views()
    info, segments = rig.transcribe()
    assert invalidations(rig) == ["checkpoint_seam"] and rig.stage.invalidations == 1
    assert info.seam_cuts == () and rig.events("SPEECH_SEAM_CUT") == []
    assert "seam_cut" not in rig.stage.rows[0] and segments
    assert rig.events("SPEECH_RECOGNITION_COMPLETED")[-1]["seam_cuts"] == 0


@pytest.mark.parametrize("value", [False, 1])
def test_ac10_a_row_with_a_malformed_seam_cut_is_a_checkpoint_row_failure(cut_run, value):
    rig = cut_run
    rig.stage.rows, rig.trace_log = [resealed(rig.rows[0], seam_cut=value)], []
    assert rig.transcribe() == rig.clean
    assert invalidations(rig) == ["checkpoint_row"] and rig.stage.invalidations == 1
    assert rig.stage.rows == rig.rows


def test_ac10_a_seam_cut_on_the_last_core_names_no_seam(cut_run):
    rig = cut_run
    rig.stage.rows, rig.trace_log = [rig.rows[0], resealed(rig.rows[1], seam_cut=True)], []
    assert rig.transcribe() == rig.clean
    assert invalidations(rig) == ["checkpoint_row"]


def earlier_row(row):
    """A row as the code before amendment 1 made it: these keys, hashed over the row without `row_sha256`. It carries the
    recipe the run uses, because it checks the row's format, not the recipe (amendment 2, R-4)."""
    kept = {key: row[key] for key in ("core", "start", "end", "pcm_sha256", "recipe", "segments")}
    return {**kept, "row_sha256": runtime.canonical_hash(kept)}


def test_ac10_a_row_made_by_the_code_before_this_change_restores_without_invalidation(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, tmp_path, reconciling_views())
    clean = rig.transcribe()
    row = earlier_row(rig.stage.rows[0])
    assert row == rig.stage.rows[0]       # a seam that reconciles writes exactly the earlier format
    assert list(row) == ["core", "start", "end", "pcm_sha256", "recipe", "segments", "row_sha256"]
    rig.stage.rows, rig.trace_log = [row], []
    assert rig.transcribe() == clean
    assert invalidations(rig) == [] and rig.events("SPEECH_CHECKPOINT_RESTORED")[0]["seam_cuts"] == 0
    assert clean[0].seam_cuts == ()


def recipe_of(rig, window_tag):
    """The recipe `runtime.transcribe` computes, with the window tag given."""
    return runtime.canonical_hash({
        "adapter": "timed-ffmpeg-ashowinfo-v1", "window": window_tag, "tools": rig.parsed.versions,
        "stream": rig.parsed.stream, "origin": str(rig.parsed.origin), "source": rig.digest,
        "binding": runtime.WHISPER_VERSION, "weights": runtime.MODEL_SHA256,
        "vad": runtime.version("webrtcvad-wheels"), "gpu": False})


def test_ac10_b1_a_prefix_staged_under_the_old_recipe_is_invalidated_once_then_runs_cleanly(cut_run):
    # Amendment 2, B1. A valid row of core 0 with `seam_cut`, made under window tag `-v5`, which the run restored
    # without a word before the recipe changed. The run's own recipe, recomputed here, carries the `-v6` tag.
    rig = cut_run
    assert rig.rows[0]["recipe"] == recipe_of(rig, "continuous-vad-dtw-seam-v6")
    old = resealed(rig.rows[0], recipe=recipe_of(rig, "continuous-vad-dtw-seam-v5"))
    assert old["seam_cut"] is True and old["recipe"] != rig.rows[0]["recipe"]
    rig.stage.rows, rig.trace_log = [old], []
    assert rig.transcribe() == rig.clean
    assert invalidations(rig) == ["checkpoint_row"] and rig.stage.invalidations == 1
    assert rig.events("SPEECH_CHECKPOINT_RESTORED") == []
    assert rig.stage.rows == rig.rows
    assert {row["recipe"] for row in rig.stage.rows} == {recipe_of(rig, "continuous-vad-dtw-seam-v6")}
    assert [f["recovered"] for f in rig.events("SPEECH_SEAM_CUT")] == [False]
