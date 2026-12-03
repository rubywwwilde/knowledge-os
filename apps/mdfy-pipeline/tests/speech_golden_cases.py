"""Seven invented recordings and the controlled model answers that make the golden version-5 notes.

`python -B tests/speech_golden_cases.py` (from the module directory, with the module's environment)
rewrites `tests/fixtures/speech_v5/*.md` (the version-2 and version-3 notes of `tests/fixtures/speech_v2/` and
`speech_v3/` are the earlier writers' bytes: they are read, never written); the golden test then pins the writer to those bytes.
"""

from pathlib import Path

import pytest

from header_fact_cases import fact
from speech_guide_harness import chapter, final_answer, outcome, run

FIXTURES = Path(__file__).parent / "fixtures" / "speech_v5"
V3 = Path(__file__).parent / "fixtures" / "speech_v3"
V2 = Path(__file__).parent / "fixtures" / "speech_v2"
DURATION = 7_200_000
PAD = " Quiet tide words." * 6


def head(n):
    return f"Fiction line {n} about the harbor."


def short(n):
    return f"Line {n}."


def recording(starts_s, pad=PAD, length_ms=4_000, label=head):
    """Segments starting at the given seconds, each `length_ms` long."""
    return [(s * 1000, s * 1000 + length_ms, label(n) + pad) for n, s in enumerate(starts_s)]


def _answer(count, chapters, brief, outcomes=(), label=head):
    def final(rows):
        texts = [label(n) for n in range(count)]
        return final_answer(rows, texts, [chapter(rows, texts, *c) for c in chapters], brief,
                            [outcome(rows, texts, *o[:3], **o[3]) for o in outcomes])
    return final


# name -> (segments, discovery plan, controlled final answer)
CASES = {
    # Brief rows without a kind; two passages in one row, one in another; Contents with a tie.
    "brief_untyped": (
        recording([0, 60, 120, 180, 240, 300]), [(0, [0, 1, 2, 3, 4, 5])],
        _answer(6, [([0, 2, 4],)],
                [("Plan the pier", [0, 3], None), ("The tide is high", [2], None)])),
    # A typed Brief row matching an outcome, and a kind that no outcome supports (dropped).
    "brief_typed": (
        recording([0, 60, 120, 180, 240, 300]), [(0, [0, 1, 2, 3, 4, 5])],
        _answer(6, [([0, 2, 4],)],
                [("We will build the pier", [1], "action"), ("A quay may be added", [3], "proposal")],
                [("action", "Build the pier", [1], {})])),
    # A Contents row with a later return: three passages, the heaviest in the middle.
    "contents_later_return": (
        recording([0, 600, 610, 1800]), [(0, [0, 1, 2, 3])],
        _answer(4, [([0, 1, 2, 3],)], [("The harbor plan returns later", [0], None)])),
    # An outcome whose actor and due phrase sit in other passages than its statement.
    "outcome_qualifiers": (
        recording([0, 100, 200, 300]), [(0, [0, 1, 2, 3])],
        _answer(4, [([0, 3],)], [("Plan the pier", [0], None)],
                [("action", "Build the pier", [0], {"actor": ("harbor", [1]), "due": ("line 2", [2])})])),
    # One topic in three passages (the heaviest in the middle) in a Brief, a Contents and an Outcome row.
    "three_timecodes": (
        recording([0, 300, 305, 310, 1500]), [(0, [0, 1, 2, 3, 4])],
        _answer(5, [([0, 1, 2, 3, 4],)],
                [("One topic returns three times", [0, 1, 2, 3, 4], "goal")],
                [("goal", "Reach the harbor", [1, 2], {})])),
    # A Brief row of 512 statement spans (ids 89 to 600) does not fit one record line: `guide-more` lines.
    "guide_more": (
        recording([n * 10 for n in range(600)], pad="", label=short),
        [(8 * k, list(range(8 * k, 8 * k + 8))) for k in range(75)],
        _answer(600, [(list(range(88)),)], [("A very long account", list(range(88, 600)), None)], label=short)),
}


# One recording with all five kinds. The value "45 seconds" lies in two segments; the fee and the limit
# share a segment. Its body has 1,500 to 2,000 characters: seven facts fit the bound 6 + floor(C / 1000) and the
# total cap is 7.
FACT_TEXTS = [
    "Ilse Brandt from the Harbor Office opens the call on 3 March at 15:00.",
    "The pier crew needs thirty seconds of lead time, so make it 45",
    "seconds, not thirty.",
    "The fee is EUR 14,200 and the crew must not leave the quay before 18:00.",
    "See clause 4 and https://example.invalid/a?b=1 for the notes.",
]
FACT_SEGMENTS = [(0, 4000, FACT_TEXTS[0] + PAD * 4), (60000, 64000, FACT_TEXTS[1]), (64000, 68000, FACT_TEXTS[2]),
                 (120000, 124000, FACT_TEXTS[3] + PAD * 4), (180000, 184000, FACT_TEXTS[4] + PAD * 4)]
FACTS = [
    fact("identity", "", ["Ilse Brandt from the Harbor Office"], party="Ilse Brandt", role="Harbor Office"),
    fact("event", "The call opens on 3 March", ["opens the call on 3 March at 15:00"], date="3 March"),
    fact("quantity", "The lead time is 45 seconds", ["make it 45\nseconds, not thirty"], amount="45 seconds"),
    fact("quantity", "The fee is EUR 14,200", ["The fee is EUR 14,200"], amount="EUR 14,200"),
    fact("requirement", "The crew must not leave before 18:00", ["the crew must not leave the quay before 18:00"],
         force="must not", date="before 18:00"),
    fact("target", "The notes are under clause 4", ["See clause 4 and"], target="clause 4"),
    fact("target", "The notes are at a link", ["https://example.invalid/a?b=1"],
         target="https://example.invalid/a?b=1"),
]


def _fact_answer(rows):
    texts = [text.split(". ", 1)[0].rstrip(".") + "." for _, _, text in FACT_SEGMENTS]
    offered = [item["id"] for row in rows for item in row.get("facts", ())]
    return final_answer(rows, texts, [chapter(rows, texts, [0, 3, 4], facts=offered)],
                        [("A call about the harbor", [0], None)])


CASES["facts_all"] = (FACT_SEGMENTS, [(0, [0, 3, 4])], _fact_answer, FACTS)


def build(name, monkeypatch):
    segments, plan, final, *rest = CASES[name]
    state, reason, markdown, _, _ = run(monkeypatch, segments, plan, final, duration_ms=DURATION,
                                        facts=rest[0] if rest else None)
    assert (state, reason) == ("done", "described")
    return markdown


if __name__ == "__main__":
    with pytest.MonkeyPatch.context() as patch:
        for case in CASES:
            (FIXTURES / f"{case}.md").write_text(build(case, patch), encoding="utf-8")
            print("wrote", case)
