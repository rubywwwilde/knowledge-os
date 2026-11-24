"""Check emitted trace events against tests/fixtures/trace_samples/image.txt."""

import logging
import re
from pathlib import Path

SAMPLE = Path(__file__).parent / "fixtures" / "trace_samples" / "image.txt"
LINE = re.compile(r"^\S+ \S+ \[IMP:(\d+)\]\[(\w+)\]\[(\w+)\] (.*)$")
PAIR = re.compile(r"(\w+)(\?)?=(\S*)")


def parse(line):
    match = LINE.match(line)
    assert match, line
    return match.group(3), {key: (bool(optional), value) for key, optional, value in PAIR.findall(match.group(4))}


def sample():
    blocks = {}
    for line in SAMPLE.read_text().splitlines():
        block, keys = parse(line)
        blocks[block] = keys
    return blocks


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.INFO)
        self.lines = []

    def emit(self, record):
        self.lines.append(f"2026-01-01 00:00:00,000 {record.getMessage()}")


def check(lines, seen):
    """Assert every line has exactly its sample line's keys, optional ones aside. Record blocks in `seen`."""
    expected = sample()
    for line in lines:
        block, keys = parse(line)
        assert block in expected, block
        required = {key for key, (optional, _) in expected[block].items() if not optional}
        allowed = set(expected[block])
        assert required <= keys.keys() <= allowed, (block, sorted(keys), sorted(allowed))
        seen.add(block)


SEEN = set()


def as_line(block, facts):
    details = " ".join(f"{key}={value}" for key, value in facts.items())
    return f"2026-01-01 00:00:00,000 [IMP:9][read_host_image][{block}] operation_id=0 sha256=0 reader=pillow {details}"
