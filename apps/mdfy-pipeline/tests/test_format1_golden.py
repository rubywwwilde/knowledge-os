"""SPEC-097 AC-6 and AC-7: with `MEMORY_OS_HARNESS_NOTE_FORMAT` absent the passes route writes what the base commit `e5d55e3` wrote."""

import json
from pathlib import Path

from golden_format1 import case


def test_format_1_is_byte_for_byte_the_bases_with_the_variable_absent():
    golden = json.loads((Path(__file__).parent / "fixtures" / "format1_golden.json").read_text(encoding="utf-8"))
    got = json.loads(json.dumps(case(), ensure_ascii=False))
    assert got["note"] == golden["note"]
    assert got["prompts"] == golden["prompts"]
    assert got["events"] == golden["events"]
