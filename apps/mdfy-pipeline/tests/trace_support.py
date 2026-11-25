"""Check emitted trace events against tests/fixtures/trace_samples/image.txt."""

import logging
import re
from pathlib import Path

from host_vocabulary import check_line, load, reasons_of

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


def check_vocabulary(message):
    """Assert one trace message (without its timestamp) passes the host vocabulary: listed keys, values in their
    form, and listed reasons. Identifiers may carry any label."""
    data, forms = load()
    problems = check_line(message, data["keys"], forms, labels=True)
    assert not problems, (message, problems)
    listed = {*data["reasons"], *data["trace_only_reasons"]}
    unlisted = [reason for reason in reasons_of(message) if reason not in listed and reason != "-"]
    assert not unlisted, (message, unlisted)


def check(lines, seen):
    """Assert every line has exactly its sample line's keys, optional ones aside, and passes the host
    vocabulary. Record blocks in `seen`."""
    expected = sample()
    for line in lines:
        block, keys = parse(line)
        assert block in expected, block
        required = {key for key, (optional, _) in expected[block].items() if not optional}
        allowed = set(expected[block])
        assert required <= keys.keys() <= allowed, (block, sorted(keys), sorted(allowed))
        check_vocabulary(line.split(" ", 2)[2])
        seen.add(block)


SEEN = set()


def as_line(block, facts, *, function="read_host_image", importance=9):
    """A test's own captured event as a trace line: the sample's operation identifier and digest pass their forms.

    A `function` among the facts (the picture emitter names `read_picture`) becomes the line's function name.
    """
    facts = dict(facts)
    function = facts.pop("function", function)
    details = " ".join(f"{key}={value}" for key, value in facts.items())
    return (f"2026-01-01 00:00:00,000 [IMP:{importance}][{function}][{block}] operation_id={'0' * 32} "
            f"sha256={'0' * 64} reader=pillow {details}")
