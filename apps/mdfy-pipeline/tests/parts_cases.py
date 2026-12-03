"""Invented notes with parts for SPEC-076: scripted fields given to `publish_text`, no model.

`python -B tests/parts_cases.py` (from the module directory) rewrites the small goldens
`tests/fixtures/text_v6/parts.md` (kind text) and `tests/fixtures/pptx_v6/parts.md` (kind PPTX); the tests pin the
writer to those bytes. `python -B tests/parts_cases.py long OUT.md [text]` writes the seeded long note (600 topics over 600
fragments in 65 parts, kind PPTX) to a file, as the web tests ask for it; it is generated, never committed.
"""

import hashlib
import random
import sys
from pathlib import Path

from memory_os.converters import pptx
from memory_os.notes import enrich_note, render_note
from memory_os.text_guide import publish_text

FIXTURES = Path(__file__).parent / "fixtures"
SEED = 20261203
TITLES = ("Harbour works", "Quay & crane: schedule", "Tides, wind (summer)", "Pilots; boats", "Fuel #2 depot",
          "Ledger — Q1", "Berth \"A\" rules", "Night [watch] crew")


class Case:
    """A note body with its fragments, spans and the helpers that quote it."""

    def __init__(self, kind, body, spans, fragments, base):
        self.kind, self.body, self.spans, self.fragments, self.base = kind, body, spans, fragments, base
        self.raw = body.encode("utf-8")

    def quote(self, number, text=None):
        """Evidence for a quote inside fragment `number` (default: the line that names the fragment)."""
        text = text or f"Quay {number} stays open for visiting boats."
        offset = self.raw.index(text.encode("utf-8"))
        return {"fragment_id": f"f{number}", "source": "native", "quote": text,
                "start_byte": offset, "end_byte": offset + len(text.encode("utf-8"))}


def deck_case(slides):
    """A PPTX note's body written by the module's converter from an invented deck, one fragment per slide."""
    import pptx_fixtures as fx
    made = fx.DeckBuilder()
    made.standard_layouts()
    for number in range(1, slides + 1):
        made.slide(fx.title(2, f"Review {number}")
                   + fx.shape(3, "Box", [fx.paragraph(f"Quay {number} stays open for visiting boats.")]))
    native = pptx.read_slides(pptx.open_deck(made.build()), lambda slide: None)
    rendered = pptx.render(native, {}, {})
    body = rendered.body
    starts = [0]
    for number in range(2, slides + 1):
        starts.append(body.index(f"## Slide {number} ·"))
    raw = body.encode("utf-8")
    cuts = [len(body[:at].encode("utf-8")) for at in starts] + [len(raw)]
    fragments = {f"f{number}": {"start_byte": lo, "end_byte": hi}
                 for number, (lo, hi) in enumerate(zip(cuts, cuts[1:]), 1)}
    digest = hashlib.sha256(b"an invented deck").hexdigest()
    base = pptx.render_pptx_note(body, digest, 4096)
    return Case("pptx", body, rendered.spans, fragments, base)


def text_case(count):
    """A plain text note, one fragment per paragraph."""
    paragraphs = [f"Quay {number} stays open for visiting boats." for number in range(1, count + 1)]
    body = "\n\n".join(paragraphs) + "\n"
    raw = body.encode("utf-8")
    cuts, at = [], 0
    for paragraph in paragraphs[:-1]:
        at += len((paragraph + "\n\n").encode("utf-8"))
        cuts.append(at)
    cuts = [0, *cuts, len(raw)]
    fragments = {f"f{number}": {"start_byte": lo, "end_byte": hi}
                 for number, (lo, hi) in enumerate(zip(cuts, cuts[1:]), 1)}
    spans = [{"start_byte": 0, "end_byte": len(raw), "eligible": True}]
    return Case("text", body, spans, fragments, render_note(body, hashlib.sha256(raw).hexdigest(), len(raw), "utf8",
                                                            kind="text"))


def topic_fields(case, count, *, title=None):
    """One chapter per fragment, each citing its own line."""
    chapters = []
    for number in range(1, count + 1):
        ref = case.quote(number)
        label = f"Topic {number}" if title is None else title(number)
        chapters.append({"title": label, "summary": f"What quay {number} does.", "evidence": [ref],
                         "concepts": [{"label": f"Quay {number}", "evidence": [ref]}]})
    ref = case.quote(1)
    return {"chapters": chapters, "synthesis": {"overview": [{"statement": "Quays stay open.", "evidence": [ref]}]}}


def part_of(case, plan, *, summaries=True, title=None, both=True):
    """`plan` lists the chapter counts of the parts; the long route's shape: `evidence` only, which binds the title
    and the summary. A part cites the first and the last of its lines."""
    parts, first = [], 1
    for number, size in enumerate(plan, 1):
        last = first + size - 1
        part = {"title": f"Part {number}" if title is None else title(number), "chapters": [first, last],
                "evidence": [case.quote(first), *([case.quote(last)] if both and last != first else [])]}
        if summaries(number) if callable(summaries) else summaries:
            part["summary"] = f"What part {number} covers."
        parts.append(part)
        first = last + 1
    return parts


def write(case, fields, trace=None, counts=None):
    header, marked = publish_text(case.body, case.spans, case.fragments, {}, fields, trace, counts, kind=case.kind)
    return header, marked, enrich_note(case.base, header, marked_body=marked)


def small(kind):
    """9 topics over 9 fragments in 3 parts: 4 topics, 1 topic (a part of one fragment, no summary), 4 topics."""
    case = text_case(9) if kind == "text" else deck_case(9)
    fields = topic_fields(case, 9, title=lambda n: TITLES[n % len(TITLES)] + f" {n}")
    fields["parts"] = part_of(case, [4, 1, 4], summaries=lambda n: n != 2, title=lambda n: TITLES[-n] + f" {n}")
    return case, fields


def long_plan(topics=600, parts=65, seed=SEED):
    """The seeded sizes of the parts: every part has at least one topic."""
    rng = random.Random(seed)
    cuts = sorted(rng.sample(range(1, topics), parts - 1))
    return [b - a for a, b in zip([0, *cuts], [*cuts, topics])]


def long_note(topics=600, parts=65, seed=SEED, trace=None, counts=None, kind="pptx"):
    """The 600-topic, 65-part note the long text produces: one chapter per fragment, `evidence` only. Kind PPTX
    (the panel's) or text (the host's `verifyNote` test; its header names the model that enriched it)."""
    case = deck_case(topics) if kind == "pptx" else text_case(topics)
    fields = topic_fields(case, topics)
    if kind == "text":
        fields["enriched_by"] = "fictional-text-model"
    rng = random.Random(seed)
    plan = long_plan(topics, parts, seed)
    fields["parts"] = part_of(case, plan, summaries=lambda n: n % 7 != 0, title=lambda n: f"{rng.choice(TITLES)} {n}")
    header, marked, markdown = write(case, fields, trace, counts)
    return case, fields, header, markdown


GOLDENS = {"text_v6/parts.md": "text", "pptx_v6/parts.md": "pptx"}

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent.parent / "scenarios"))
    if sys.argv[1:2] == ["long"]:
        Path(sys.argv[2]).write_text(long_note(kind=sys.argv[3] if len(sys.argv) > 3 else "pptx")[3], encoding="utf-8")
        print("wrote", sys.argv[2])
    else:
        for name, kind in GOLDENS.items():
            case, fields = small(kind)
            (FIXTURES / name).parent.mkdir(exist_ok=True)
            (FIXTURES / name).write_text(write(case, fields)[2], encoding="utf-8")
            print("wrote", name)
