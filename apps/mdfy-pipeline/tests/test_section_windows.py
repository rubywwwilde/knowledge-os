"""Only an oversized paragraph of native text is cut inside, at the line starts that change nothing it renders."""

import pytest

from memory_os.section_windows import SectionMapError, SectionSource


def _windows(body, cap):
    span = {"start_byte": 0, "end_byte": len(body.encode("utf-8")), "eligible": True}
    return list(SectionSource(body, [span], paginated=False).windows(cap=cap))


def test_oversized_paragraph_splits_at_line_starts():
    body = "[12:32] Мира: Opening line.\nSecond sentence stays with Mira.\nThird sentence."
    windows = _windows(body, 40)
    assert [body[part.start:part.end] for part in windows] == body.splitlines(keepends=True)
    assert all(part.end - part.start <= 40 for part in windows)


@pytest.mark.parametrize("body", ["```txt\n" + "line\n" * 10 + "```\n",
                                  "Mira: `start\n" + "over line\n" * 5 + "end`\n"])
def test_oversized_protected_block_keeps_failure(body):
    with pytest.raises(SectionMapError, match="section_map_limit"):
        _windows(body, 25)
