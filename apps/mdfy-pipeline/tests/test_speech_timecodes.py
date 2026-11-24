"""The selection of visible timecodes from indexed spans, on constructed timelines."""

from memory_os.speech.timecodes import derive, passages


def shown(fields, where, timeline, *, outcome=False):
    """Return the label text of a row; `where` maps a span ID to its segment ordinal."""
    return derive(fields, where, timeline, outcome=outcome)[1]


def at(*starts, length=1000):
    return [(start, start + length) for start in starts]


def test_one_segment_floors_the_start_and_ceils_the_end():
    assert shown({"statement": [1]}, {1: 1}, [(61_500, 62_100)]) == "[0:01:01–0:01:03](#speech-s1)"
    assert shown({"statement": [1]}, {1: 1}, [(61_000, 62_000)]) == "[0:01:01–0:01:02](#speech-s1)"


def test_a_passage_crossing_an_hour_has_unpadded_hours():
    assert shown({"statement": [1]}, {1: 1}, [(3_599_000, 3_601_000)]) == "[0:59:59–1:00:01](#speech-s1)"


def test_a_gap_of_exactly_20_seconds_joins_and_one_millisecond_more_does_not():
    joined = shown({"statement": [1, 2]}, {1: 1, 2: 2}, [(0, 1000), (21_000, 22_000)])
    assert joined == "[0:00:00–0:00:22](#speech-s1)"
    apart = shown({"statement": [1, 2]}, {1: 1, 2: 2}, [(0, 1000), (21_001, 22_001)])
    assert apart == "[0:00:00–0:00:01](#speech-s1) [0:00:21–0:00:23](#speech-s2)"


def test_a_passage_of_exactly_120_seconds_stays_one_and_one_millisecond_more_splits():
    chain = [(0, 10_000), (25_000, 40_000), (55_000, 70_000), (85_000, 100_000), (110_000, 120_000)]
    where = {n: n for n in range(1, 6)}
    assert [p.reached for p in passages((1, 2, 3, 4, 5), chain)] == [(1, 2, 3, 4, 5)]
    assert shown({"statement": [1, 2, 3, 4, 5]}, where, chain) == "[0:00:00–0:02:00](#speech-s1)"
    longer = [*chain[:4], (110_000, 120_001)]
    assert [p.reached for p in passages((1, 2, 3, 4, 5), longer)] == [(1, 2, 3, 4), (5,)]
    assert shown({"statement": [1, 2, 3, 4, 5]}, where, longer) == (
        "[0:00:00–0:01:40](#speech-s1) [0:01:50–0:02:01](#speech-s5)")


def test_unreached_segments_inside_a_passage_belong_to_it():
    line = at(0, 10_000, 20_000)
    assert shown({"statement": [1, 2]}, {1: 1, 2: 3}, line) == "[0:00:00–0:00:21](#speech-s1)"


def test_a_tie_in_weight_takes_the_earlier_passage_first_and_output_is_chronological():
    timeline = at(0, 1000, 100_000, 101_000)
    where = {1: 1, 2: 2, 3: 3, 4: 4}
    selection, text = derive({"statement": [1, 2, 3, 4]}, where, timeline, outcome=False)
    assert [p.first for p in selection.passages] == [1, 3]
    assert [p.first for p in selection.shown] == [1, 3]
    assert text == "[0:00:00–0:00:02](#speech-s1) [0:01:40–0:01:42](#speech-s3)"


def test_heaviest_then_latest_then_earliest_and_at_most_three():
    # Passages: A one span, B three spans, C one span, D one span (the latest).
    timeline = at(0, 100_000, 101_000, 102_000, 200_000, 300_000)
    where = {n: n for n in range(1, 7)}
    selection, _ = derive({"statement": [1, 2, 3, 4, 5, 6]}, where, timeline, outcome=False)
    assert [p.first for p in selection.passages] == [1, 2, 5, 6]
    assert [p.first for p in selection.shown] == [1, 2, 6]  # earliest, heaviest, latest; C is dropped
    assert selection.reached == (1, 2, 3, 4, 5, 6)


def test_an_outcome_shows_the_passages_of_its_qualifiers_in_the_fixed_order():
    timeline = at(0, 100_000, 200_000, 300_000, 400_000)
    where = {n: n for n in range(1, 6)}
    fields = {"statement": [1], "scope": [2], "condition": [3], "attribution": [4], "actor": [5]}
    selection, _ = derive(fields, where, timeline, outcome=True)
    # (i) and (ii) take s1; then actor (s5) and condition (s3) fill the room; scope and attribution do not fit.
    assert [p.first for p in selection.shown] == [1, 3, 5]
    brief, _ = derive({"statement": [1]}, where, timeline, outcome=False)
    assert [p.first for p in brief.shown] == [1]


def test_actor_and_due_in_separate_passages_are_both_shown():
    timeline = at(0, 100_000, 200_000)
    selection, text = derive({"statement": [1], "actor": [2], "due": [3]}, {1: 1, 2: 2, 3: 3}, timeline,
                             outcome=True)
    assert [p.first for p in selection.shown] == [1, 2, 3]
    assert text.count("](#speech-s") == 3


def test_a_contents_row_shows_only_the_passages_of_its_description():
    timeline = at(0, 100_000, 200_000)
    fields = {"title": [1], "description": [2], "keywords": [[3]]}
    selection, _ = derive(fields, {1: 1, 2: 2, 3: 3}, timeline, outcome=False)
    assert [p.first for p in selection.passages] == [1, 2, 3]
    assert [p.first for p in selection.shown] == [2]
    assert selection.reached == (1, 2, 3)


def test_a_one_segment_recording_has_one_range():
    timeline = [(0, 5_000)]
    assert shown({"statement": [1, 2], "actor": [3]}, {1: 1, 2: 1, 3: 1}, timeline, outcome=True) == (
        "[0:00:00–0:00:05](#speech-s1)")


def test_a_tie_is_decided_for_the_earlier_passage_by_step_one_alone():
    # Four passages: A one span, B two, C two, D one. B and C tie; step (i) must take B (the earlier),
    # step (ii) takes D (the latest) and step (iv) A (the earliest). A wrong tie-break shows C, not B.
    timeline = at(0, 100_000, 101_000, 200_000, 201_000, 300_000)
    where = {n: n for n in range(1, 7)}
    selection, _ = derive({"statement": [1, 2, 3, 4, 5, 6]}, where, timeline, outcome=False)
    assert [p.first for p in selection.passages] == [1, 2, 4, 6]
    assert [p.first for p in selection.shown] == [1, 2, 6]


def test_the_gap_is_measured_from_the_previous_reached_segment_not_the_previous_timeline_segment():
    # Segment 2 is not reached. From reached segment 1 (ends 1 s) segment 3 starts 39 s later: two
    # passages. Measured from segment 2 (ends 35 s) the gap would be 5 s and they would join.
    timeline = [(0, 1_000), (15_000, 35_000), (40_000, 41_000)]
    assert [p.reached for p in passages((1, 3), timeline)] == [(1,), (3,)]
    assert shown({"statement": [1, 2]}, {1: 1, 2: 3}, timeline) == (
        "[0:00:00–0:00:01](#speech-s1) [0:00:40–0:00:41](#speech-s3)")
