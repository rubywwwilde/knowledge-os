"""Bounded PCM core partition and native-segment seam reconciliation."""

from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
import math
import re
import unicodedata

from .probe_decode import MediaFailure, RATE

CORE = 25 * RATE
CONTEXT = 2 * RATE
FRAME = 30 * RATE // 1000
PAUSE = 10
MAX_WINDOWS = 4096


@dataclass(frozen=True)
class Window:
    number: int
    start: Fraction
    end: Fraction
    origin: Fraction
    pcm: memoryview
    voiced: tuple[tuple[Fraction, Fraction], ...]
    digest: str


def stamp(origin, samples):
    return origin + Fraction(samples, RATE)


def ms(value):
    return math.floor(value * 1000 + Fraction(1, 2))


def voice_frames(pcm):
    try:
        import webrtcvad
    except ImportError as error:
        raise MediaFailure("media_dependency_unavailable", "windows", "vad_import") from error
    vad = webrtcvad.Vad(2)
    for offset in range(0, len(pcm) // 2, FRAME):
        frame = bytes(pcm[2 * offset:2 * (offset + FRAME)])
        # Classify the short tail at the proper VAD frame size.
        if vad.is_speech(frame.ljust(FRAME * 2, b"\0"), RATE):
            yield offset


def pause(pcm, core_offset):
    # Scan the last pause-search region with bounded VAD preroll.
    start = core_offset + CORE - 3 * RATE
    end = core_offset + CORE
    voiced = set(voice_frames(memoryview(pcm)[2 * start:2 * end]))
    quiet = 0
    count = (end - start) // FRAME
    for i in reversed(range(count)):
        if i * FRAME in voiced:
            quiet = 0
        else:
            quiet += 1
            if quiet >= PAUSE and i * FRAME >= RATE:
                return start + (i + PAUSE // 2) * FRAME
    return end


class Partition:
    def __init__(self):
        self.core_count = 0
        self.peak_pcm_bytes = 0
        self.cursor = Fraction(0)
        self.digest = sha256(b"timed-pcm-v1\0")
        self.buffer = bytearray()
        self.origin = Fraction(0)
        self.core_offset = 0

    def window(self, start, end, origin, pcm, voiced):
        if self.core_count >= MAX_WINDOWS:
            raise MediaFailure("media_limit", "windows", "window_count")
        if self.cursor != start or not start < end <= start + Fraction(CORE, RATE):
            raise MediaFailure("media_timeline_invalid", "windows", "core_coverage")
        number = self.core_count
        self.core_count += 1
        self.cursor = end
        return Window(number, start, end, origin, pcm, voiced, self.digest.hexdigest())

    def silent(self, end):
        while self.cursor < end:
            stop = min(end, stamp(self.cursor, CORE))
            self.digest.update(f"gap:{self.cursor}:{stop}\0".encode("ascii"))
            yield self.window(self.cursor, stop, self.cursor, memoryview(b""), ())

    def flush(self, final):
        while True:
            samples = len(self.buffer) // 2
            available = samples - self.core_offset
            if not available or (not final and available < CORE + CONTEXT):
                return
            if available <= CORE:
                stop = samples
            else:
                stop = pause(self.buffer, self.core_offset)
            head = max(self.core_offset - CONTEXT, 0)
            tail = min(stop + CONTEXT, samples)
            start, end = stamp(self.origin, self.core_offset), stamp(self.origin, stop)
            input_origin = stamp(self.origin, head)
            self.digest.update(f"core:{start}:{end}\0".encode("ascii"))
            self.digest.update(memoryview(self.buffer)[2 * self.core_offset:2 * stop])
            # The view is transient. The consumer releases it before advancing.
            with memoryview(self.buffer)[2 * head:2 * tail] as pcm:
                voiced = tuple(
                    (stamp(input_origin, frame), stamp(input_origin, min(frame + FRAME, tail - head)))
                    for frame in voice_frames(pcm)
                )
                yield self.window(start, end, input_origin, pcm, voiced)
            keep = max(stop - CONTEXT, 0)
            del self.buffer[:keep * 2]
            self.origin = stamp(self.origin, keep)
            self.core_offset = stop - keep

    def windows(self, blocks, decode):
        input_end = Fraction(0)
        for start, data in blocks:
            if start != input_end:
                yield from self.flush(final=True)
                yield from self.silent(start)
                self.buffer.clear()
                self.origin, self.core_offset = start, 0
            self.buffer.extend(data)
            self.peak_pcm_bytes = max(self.peak_pcm_bytes, len(self.buffer) + len(data))
            input_end = stamp(start, len(data) // 2)
            yield from self.flush(final=False)
        yield from self.flush(final=True)
        yield from self.silent(decode.duration)


def active_span(window):
    if not window.voiced:
        return None
    start = max(window.origin, window.voiced[0][0] - Fraction(1, 2))
    end = min(stamp(window.origin, len(window.pcm) // 2), window.voiced[-1][1] + Fraction(1, 2))
    return start, end


def overlaps(a, b):
    return max(a[0], b[0]) < min(a[1], b[1])


def tokens(text):
    folded = unicodedata.normalize("NFKC", text).casefold()
    return tuple(re.findall(r"[^\W_]+", folded))


def contains_text(longer, shorter):
    first, second = tokens(longer[2]), tokens(shorter[2])
    if not first or not second:
        return longer[2] == shorter[2]
    included = first == second or len(second) >= 2 and (
        first[:len(second)] == second or first[-len(second):] == second)
    if not included:
        return False
    left = lexical_anchors(longer)
    right = lexical_anchors(shorter)
    if not left or not right:
        if first == second:
            return abs(longer[0] - shorter[0]) <= Fraction(3, 5)
        return not left and not right
    return any(
        all(x == y and abs(a - b) <= Fraction(3, 5)
            for (a, x), (b, y) in zip(left[i:i + len(right)], right))
        for i in {0, len(left) - len(right)} if i >= 0 and i + len(right) <= len(left)
    )


def lexical_anchors(segment):
    return [(time, key) for time, literal in getattr(segment, "words", ())
            for key in tokens(literal)]


def context_score(segment, bounds):
    return min(segment[0] - bounds[0], bounds[1] - segment[1])


@dataclass
class View:
    start: Fraction
    end: Fraction
    bounds: tuple[Fraction, Fraction]
    segments: list
    durable: bool = False
    voiced: tuple[tuple[Fraction, Fraction], ...] = ()


class AlignedSegment(tuple):
    """A native segment triple with transient, playback-clock word anchors."""

    def __new__(cls, start, end, text, words):
        result = super().__new__(cls, (start, end, text))
        result.words = words
        return result


def splice_key(words, index, edge):
    time, literal, segment, _ = words[index]
    next_time, next_word, next_segment, _ = words[index + 1]
    if (not edge[0] <= time <= next_time < edge[1] or next_time - time > Fraction(3, 2)
            or next_segment - segment > 1):
        return None
    first = tokens(literal)
    second = tokens(next_word)
    if first and second:
        return first, second
    return None


def seam_words(view):
    return [(time, text, segment_index, word_index)
            for segment_index, segment in enumerate(view.segments)
            for word_index, (time, text) in enumerate(getattr(segment, "words", ()))]


def word_keys(view, edge):
    words = seam_words(view)
    keys = {}
    for index in range(len(words) - 1):
        if key := splice_key(words, index, edge):
            keys.setdefault(key, []).append((*words[index], words[index + 1][0]))
    return keys


def split_aligned(segment, index, boundary, *, before):
    words = segment.words[:index] if before else segment.words[index:]
    a, b = (segment[0], boundary) if before else (boundary, segment[1])
    text = " ".join("".join(literal for _, literal in words).split())
    if text and ms(a) < ms(b) and all(a <= time < b for time, _ in words):
        return AlignedSegment(a, b, text, words)
    return None


def join_aligned(left, right, center, edge):
    """Join native reads at a unique, time-corroborated phrase in their overlap."""
    edge = max(left.bounds[0], right.bounds[0], edge[0]), min(left.bounds[1], right.bounds[1], edge[1])
    left_keys, right_keys = word_keys(left, edge), word_keys(right, edge)
    candidates = []
    for key in left_keys.keys() & right_keys.keys():
        if len(left_keys[key]) != 1 or len(right_keys[key]) != 1:
            continue
        a, b = left_keys[key][0], right_keys[key][0]
        if max(abs(a[0] - b[0]), abs(a[-1] - b[-1])) <= Fraction(3, 5):
            candidates.append((abs(b[0] - center), abs(a[0] - b[0]), a, b))
    for _, _, (left_time, _, i, k, _), (boundary, _, j, h, _) in sorted(candidates):
        head = left.segments[:i]
        if k:
            part = split_aligned(left.segments[i], k, min(left_time, boundary), before=True)
            if part is None:
                continue
            head.append(part)
        tail = right.segments[j + 1:]
        part = split_aligned(right.segments[j], h, boundary, before=False)
        if part is None or (head and head[-1][1] > part[0]):
            continue
        tail.insert(0, part)
        combined = head + tail
        if any(a[1] > b[0] for a, b in zip(combined, combined[1:])):
            continue
        return combined
    raise MediaFailure("media_recognition_failed", "windows", "seam_conflict")


ORDER_COUNTS = ("self_overlap_trimmed", "self_overlap_ms", "subms_dropped", "subms_chars")


def moved(segment, start):
    """The segment with its start moved later. Its text stays whole. It keeps its word times only when every word lies at
    or after the new start; otherwise it becomes word-less."""
    words = getattr(segment, "words", None)
    if words is None:
        return start, segment[1], segment[2]
    return AlignedSegment(start, segment[1], segment[2],
                          words if all(time >= start for time, _ in words) else ())


def order_view(segments, counts):
    """Put one view's segments in order before anything reads them (SPEC-010 amendment 3, extension).

    Sort by start, stably; move the start of a segment that starts before the running end to that end; drop a segment
    that is empty after millisecond rounding; the running end never moves back. Text is never rewritten and no start
    moves earlier. `counts` gets `self_overlap_trimmed`, `self_overlap_ms`, `subms_dropped`, `subms_chars`, and
    `alignments_dropped` for a moved segment that lost its word times."""
    ordered, end = [], None
    for segment in sorted(segments, key=lambda s: s[0]):
        if end is not None and segment[0] < end:
            counts["self_overlap_trimmed"] += 1
            counts["self_overlap_ms"] += ms(min(end, segment[1])) - ms(segment[0])
            before = getattr(segment, "words", ())
            segment = moved(segment, end)
            if before and not segment.words:
                counts["alignments_dropped"] += 1
        if ms(segment[0]) >= ms(segment[1]):
            counts["subms_dropped"] += 1
            counts["subms_chars"] += len(" ".join(segment[2].split()))
            continue
        ordered.append(segment)
        end = segment[1] if end is None else max(end, segment[1])
    return ordered


def check_resolution(owned, following, seam):
    """A seam resolution checks its own output (SPEC-010 amendment 3, extension): the owned segments, in the order
    given (each caller passes the list in the order it publishes it, amendment 4, R-2), are ordered, nonoverlapping and
    nonempty after rounding, and so are the following segments that start at or after the seam, which also start at or
    after the last owned end."""
    end = None
    for segment in owned:
        if (end is not None and segment[0] < end) or ms(segment[0]) >= ms(segment[1]):
            raise MediaFailure("media_recognition_failed", "windows", "seam_conflict")
        end = segment[1]
    for segment in sorted((s for s in following if s[0] >= seam), key=lambda s: (s[0], s[1])):
        if (end is not None and segment[0] < end) or ms(segment[0]) >= ms(segment[1]):
            raise MediaFailure("media_recognition_failed", "windows", "seam_conflict")
        end = segment[1]


FLOOR_COUNTS = ("floor_trimmed", "floor_ms", "floor_handed", "floor_dropped", "floor_chars")


def above_floor(segments, floor, core_end, counts, *, final=False):
    """Step F of SPEC-010 amendment 4: a core never publishes before the previous core's end. `segments` are the core's
    owned segments, sorted and nonoverlapping. Returns `(kept, handed)`.

    With E starting at `floor`: a segment starting at or after E is kept as it is; one starting before E has its start
    moved to E (text whole, word times kept only when every word is at or after E, else `alignments_dropped`); one empty
    in milliseconds after the move lies wholly before the floor and is dropped (`floor_dropped`, `floor_chars`); one
    whose moved start is at or after `core_end` belongs to the next core and is handed over (`floor_handed`); in the final
    core (`final`) there is no next core, and such a segment is only dropped and counted (`floor_dropped`). Each moved
    segment that is kept or handed counts in `floor_trimmed`, and `floor_ms` adds `ms(min(E, end)) - ms(start)`, when
    the move is at least a millisecond (`ms(E) > ms(start)`)."""
    kept, handed, end = [], [], floor
    for segment in segments:
        if segment[0] >= end:
            kept.append(segment)
            end = max(end, segment[1])
            continue
        shifted = moved(segment, end)
        if ms(end) >= ms(segment[1]):
            counts["floor_dropped"] += 1
            counts["floor_chars"] += len(" ".join(segment[2].split()))
            continue
        if final and shifted[0] >= core_end:
            counts["floor_dropped"] += 1
            counts["floor_chars"] += len(" ".join(segment[2].split()))
            continue
        if ms(end) > ms(segment[0]):
            counts["floor_trimmed"] += 1
            counts["floor_ms"] += ms(min(end, segment[1])) - ms(segment[0])
        if getattr(segment, "words", ()) and not shifted.words:
            counts["alignments_dropped"] += 1
        if shifted[0] >= core_end:
            counts["floor_handed"] += 1
            handed.append(shifted)
        else:
            kept.append(shifted)
        end = max(end, segment[1])
    return kept, handed


def partition_join(left, right, segments):
    owned = sorted((s for s in segments if left.start <= s[0] < left.end), key=lambda s: (s[0], s[1]))
    following = [s for s in segments if s[0] >= left.end]
    check_resolution(owned, following, left.end)
    right.segments = following
    return owned, 1


def quiet_halves(view, start, end, *, before):
    midpoint = (start + end) / 2
    selected = []
    for segment in view.segments:
        a, b, _ = segment
        if (before and b <= midpoint) or (not before and a >= midpoint):
            selected.append(segment)
            continue
        if not a < midpoint < b:
            continue
        words = getattr(segment, "words", ())
        if not words or any(start < time < end for time, _ in words):
            return None
        index = sum(time <= start for time, _ in words)
        if before and index:
            part = split_aligned(segment, index, midpoint, before=True)
        elif not before and index < len(words):
            part = split_aligned(segment, index, words[index][0], before=False)
        else:
            continue
        if part is None:
            return None
        selected.append(part)
    return selected


def join_with_quiet(left, right, center, edge, voiced):
    try:
        return join_aligned(left, right, center, edge)
    except MediaFailure as error:
        start = max(left.bounds[0], right.bounds[0], edge[0])
        stop = min(left.bounds[1], right.bounds[1], edge[1])
        gaps = []
        for a, b in voiced:
            end = min(a, stop)
            if end - start >= Fraction(1, 4):
                gaps.append((start, end))
            start = max(start, b)
        if stop - start >= Fraction(1, 4):
            gaps.append((start, stop))
        for a, b in sorted(gaps, key=lambda ab: abs(sum(ab) / 2 - center)):
            head = quiet_halves(left, a, b, before=True)
            tail = quiet_halves(right, a, b, before=False)
            if head is not None and tail is not None:
                return head + tail
        raise error


def reconcile_bridge(left, right, bridge):
    """Use an independent center view only when both joins can be corroborated."""
    seam = left.end
    before = join_with_quiet(left, bridge, seam - 2, (bridge.bounds[0], seam), bridge.voiced)
    combined = View(left.start, right.end, (left.bounds[0], bridge.bounds[1]), before)
    return partition_join(left, right, join_with_quiet(
        combined, right, seam + 2, (seam, bridge.bounds[1]), bridge.voiced))


def reconcile(left, right):
    try:
        return reconcile_segments(left, right)
    except MediaFailure:
        if left.durable:
            raise
        return partition_join(left, right, join_aligned(left, right, left.end, left.bounds))


def reconcile_segments(left, right):
    """Resolve one seam, leaving unowned lookahead out of the published core."""
    seam = left.end
    owned = [s for s in left.segments if left.start <= s[0] < seam]
    following = list(right.segments)
    suppressed = 0
    # Match only native ranges near this seam. Copies wholly inside left remain
    # context for the right and will be excluded by its ownership rule.
    for segment in list(owned):
        if segment[1] <= seam - Fraction(CONTEXT, RATE):
            continue
        candidates = [s for s in following if overlaps(s, segment)]
        # A left sentence immediately before a crossing can touch the next
        # sentence in the right view. Reconcile its context copy as well.
        if not candidates or (segment[1] <= seam and not any(
                s[0] < seam < s[1] for s in candidates)):
            continue
        matches = [s for s in candidates if contains_text(segment, s)]
        exact = [s for s in matches if tokens(segment[2]) == tokens(s[2])]
        if len(exact) == 1:
            candidate = exact[0]
        elif len(matches) == 1:
            candidate = matches[0]
        else:
            raise MediaFailure("media_recognition_failed", "windows", "seam_conflict")
        following.remove(candidate)
        suppressed += 1
        right_contains = contains_text(candidate, segment)
        if (not left.durable and right_contains
                and context_score(candidate, right.bounds) > context_score(segment, left.bounds)):
            chosen = candidate
        else:
            chosen = segment
        # Matching text can have adjacent token boundaries one tick apart
        # between the two native views. Use the corroborating boundary,
        # preserving the saved left interval when recovering.
        for neighbor in candidates:
            if neighbor == candidate or not overlaps(chosen, neighbor):
                continue
            if (candidate[1] != neighbor[0]
                    or not 0 < chosen[1] - neighbor[0] <= Fraction(1, 50)):
                raise MediaFailure("media_recognition_failed", "windows", "seam_conflict")
            if left.durable:
                following.remove(neighbor)
                following.append((chosen[1], neighbor[1], neighbor[2]))
            else:
                chosen = (chosen[0], neighbor[0], chosen[2])
        owned.remove(segment)
        if chosen[0] < seam:
            owned.append(chosen)
        else:
            following.append(chosen)
    # A right view can discover a genuine crossing segment missing from left.
    for segment in tuple(following):
        if left.start <= segment[0] < seam < segment[1]:
            if left.durable:
                raise MediaFailure("media_recognition_failed", "windows", "seam_conflict")
            if any(overlaps(segment, other) for other in owned):
                raise MediaFailure("media_recognition_failed", "windows", "seam_conflict")
            owned.append(segment)
            following.remove(segment)
    check_resolution(sorted(owned), following, seam)
    right.segments = sorted(following)
    return sorted(owned), suppressed


@dataclass(frozen=True)
class Cut:
    """What `cut_seam` did: the left core's owned segments and the counts the log reports."""
    owned: list
    suppressed: int
    split: int
    whole: int
    suppressed_ms: int = 0
    repeated_ms: int = 0


def merged(spans):
    """The union of intervals as disjoint, ordered intervals."""
    result = []
    for a, b in sorted(spans):
        if result and a <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], b))
        else:
            result.append((a, b))
    return result


def measure(spans):
    return sum((b - a for a, b in merged(spans)), Fraction(0))


def cut_seam(left, right):
    """Cut a seam by word times when neither the two views nor the seam re-read reconcile it (SPEC-010, amendments 1 and 2).

    The left view gives the words before the cut point and the right view the words from it. A segment without
    word times is kept whole or dropped, never split. Recognized text is never rewritten: a part is a whole
    segment or a run of its own words. Like `reconcile`, it replaces `right.segments` and returns what the left
    core owns, with the counts the log reports."""
    seam = left.end
    context = Fraction(CONTEXT, RATE)
    sides = [(0, left.bounds, s) for s in left.segments if left.start <= s[0] < seam]
    sides += [(1, right.bounds, s) for s in right.segments if s[1] > seam]
    bare = sorted((n for n, (_, _, s) in enumerate(sides) if not getattr(s, "words", ())),
                  key=lambda n: (-context_score(sides[n][2], sides[n][1]), sides[n][0], sides[n][2][0]))
    dropped = 0
    lost, covered = [], []       # intervals dropped or cut away, and intervals a published segment reads
    # Step 2. A word-less candidate that overlaps one already kept is dropped when at most the context width of it is
    # uncovered by the kept ones, and kept as well when more is. Exact times, no rounding.
    kept = []
    for n in bare:
        a, b = sides[n][2][0], sides[n][2][1]
        touching = [m for m in kept if overlaps(sides[n][2], sides[m][2])]
        if touching and (b - a) - measure(
                [(max(a, sides[m][2][0]), min(b, sides[m][2][1])) for m in touching]) <= context:
            dropped += 1
            lost.append((a, b))
        else:
            kept.append(n)
    # Step 2b. The kept readings do not overlap: a start before the running end moves to it, the text stays whole, and
    # a segment empty after the move is dropped, its interval lying inside the earlier ones.
    shown, placed, end, repeated = {}, [], None, Fraction(0)
    for n in sorted(kept, key=lambda n: (sides[n][2][0], sides[n][0])):
        segment = sides[n][2]
        shown[n] = segment
        if end is not None and segment[0] < end:
            if ms(end) >= ms(segment[1]):
                dropped += 1
                lost.append((segment[0], segment[1]))
                continue
            repeated += end - segment[0]
            shown[n] = moved(segment, end)
        placed.append(n)
        covered.append((segment[0], segment[1]))
        end = segment[1] if end is None else max(end, segment[1])
    kept = set(placed)
    # Step 3. The cut points, from the moved intervals: the left view stops where a kept right segment without
    # words starts before the seam, and the right view starts where a kept left one ends after it.
    point = min([seam] + [shown[n][0] for n in kept if sides[n][0] and shown[n][0] < seam])
    back = max([seam] + [shown[n][1] for n in kept if not sides[n][0] and shown[n][1] > seam])
    whole = sum(1 for n in kept if shown[n][0] < seam < shown[n][1])
    split = 0
    owned, following = [], []
    for n, (side, _, segment) in enumerate(sides):
        words = getattr(segment, "words", ())
        if not words:
            if n in kept:
                (owned if shown[n][0] < seam else following).append(shown[n])
            continue
        if side == 0:
            if segment[1] <= point:
                owned.append(segment)
                covered.append((segment[0], segment[1]))
                continue
            before = sum(time < point for time, _ in words) if segment[0] < point else 0
            part = split_aligned(segment, before, point, before=True) if before else None
        else:
            if segment[0] >= back:
                following.append(segment)
                covered.append((segment[0], segment[1]))
                continue
            after = sum(time < back for time, _ in words)
            part = (split_aligned(segment, after, words[after][0], before=False)
                    if segment[1] > back and after < len(words) else None)
        if part is None:
            dropped += 1
            lost.append((segment[0], segment[1]))
        else:
            split += 1
            (owned if side == 0 else following).append(part)
            covered.append((part[0], part[1]))
            lost.append((part[1], segment[1]) if side == 0 else (segment[0], part[0]))
    right.segments = sorted(following, key=lambda s: (s[0], s[1]))
    # What no published segment reads: the union of what was dropped or cut away, minus what published ones cover.
    # A whole or moved segment covers its original interval, a part its own. An upper estimate: pauses count.
    lost = merged(lost)
    gone = measure(lost) - sum((max(Fraction(0), min(b, d) - max(a, c)) for a, b in lost for c, d in merged(covered)),
                               Fraction(0))
    return Cut(sorted(owned, key=lambda s: (s[0], s[1])), dropped, split, whole, ms(gone), ms(repeated))
