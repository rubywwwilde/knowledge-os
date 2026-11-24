"""A session-wide collector: every trace line a test emits in-process must be known to the host."""

import logging

import pytest

from host_vocabulary import EVENT, check_line, load, reasons_of


class Collector(logging.Handler):
    def __init__(self, keys, forms, reasons):
        super().__init__(logging.DEBUG)
        self.keys, self.forms, self.reasons = keys, forms, reasons
        self.seen = set()
        self.problems = []

    def emit(self, record):
        try:
            message = record.getMessage()
        except Exception:
            return
        if EVENT.match(message) is None:
            return
        for problem in check_line(message, self.keys, self.forms, labels=True):
            self.problems.append((record.name, message.split("]")[2][1:], *problem))
        for reason in reasons_of(message):
            if reason not in self.reasons and reason != "-":
                self.problems.append((record.name, message.split("]")[2][1:], "unlisted_reason", "reason", reason))
        self.seen.add(message)


@pytest.fixture(scope="session", autouse=True)
def host_vocabulary_collector():
    data, forms = load()
    collector = Collector(data["keys"], forms, {*data["reasons"], *data["trace_only_reasons"]})
    logger = logging.getLogger("memory_os")
    logger.addHandler(collector)
    yield collector
    logger.removeHandler(collector)
    unique = sorted({row for row in collector.problems})
    assert not unique, (
        "the module emitted trace keys, values or reasons the host does not know (add them to "
        "tests/fixtures/host_vocabulary.json and the host's sets, or stop emitting them):\n"
        + "\n".join(map(str, unique[:40]))
    )
