"""Packing and bounds of the self-contained version 3 index."""

import json

import pytest

from memory_os.compact_index import LINE_LIMIT, encode_record, fragment_records, guide_records
from memory_os.section_windows import SectionMapError


def test_annotation_records_retain_canonical_order_and_use_byte_limit():
    rows = [[ordinal, "Камень", "отмечает", "a-b ~~ < & >", [1], ["Мира", [1]]]
            for ordinal in range(1, 100)]
    lines = list(fragment_records(1, 0, 9, {"spans": [[1, 0, 9]], "claims": rows}))
    assert len(lines) > 2
    decoded = [json.loads(line) for line in lines]
    assert decoded[0][:4] == ["fragment", 1, 0, 9]
    assert decoded[0][4]["spans"] == [[1, 0, 9]]
    assert all(row[:2] == ["more", 1] for row in decoded[1:])
    assert [claim for row in decoded for claim in row[-1]["claims"]] == rows
    assert all(len(line) <= LINE_LIMIT for line in lines)
    assert all(not any(byte in line for byte in (b"-", b"<", b">", b"&")) for line in lines)
    for row, next_row in zip(decoded, decoded[1:]):
        row[-1]["claims"].append(next_row[-1]["claims"][0])
        assert len(encode_record(row)) > LINE_LIMIT


def test_largest_tuple_fits_continuation_without_truncation():
    section = {"concepts": [[1, "x" * 2012, [1]]]}
    assert len(encode_record(["more", 1, section])) <= LINE_LIMIT
    assert len(encode_record(["fragment", 1, 0, 12345, section])) > LINE_LIMIT
    initial, extra = map(json.loads, fragment_records(1, 0, 12345, section))
    assert initial[-1] == {}
    assert extra == ["more", 1, section]
    with pytest.raises(SectionMapError, match="section_map_limit"):
        list(fragment_records(1, 0, 9, {"concepts": [[1, "ё" * LINE_LIMIT, [1]]]}))


def test_large_guide_fields_have_ordered_maximal_continuations():
    refs = list(range(1, 1600))
    fields = {"title": refs, "description": [2, 4], "keywords": [[3], refs]}
    lines = list(guide_records("t1", None, fields))
    rows = [json.loads(line) for line in lines]
    assert rows[0] == ["guide", "t1", None, {}]
    assert all(len(line) <= LINE_LIMIT for line in lines)
    expected = [("title", None, refs), ("description", None, [2, 4]),
                ("keywords", 1, [3]), ("keywords", 2, refs)]
    index = 1
    for field, ordinal, expected_ids in expected:
        restored = []
        while index < len(rows) and rows[index][2:4] == [field, ordinal]:
            row = rows[index]
            assert row[:2] == ["guide-more", "t1"]
            restored.extend(row[-1])
            index += 1
            if index < len(rows) and rows[index][2:4] == [field, ordinal]:
                assert len(encode_record([*row[:-1], [*row[-1], rows[index][-1][0]]])) > LINE_LIMIT
        assert restored == expected_ids
    assert index == len(rows)


def test_a_reference_longer_than_a_line_is_refused_not_looped_on():
    import pytest
    from memory_os.section_windows import SectionMapError
    with pytest.raises(SectionMapError):
        list(guide_records("t1", None, {"title": ["x" * (LINE_LIMIT + 10)]}))
