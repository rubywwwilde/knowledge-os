"""Derive the visible playback timecodes of a version-2 guide row from its indexed spans.

This is the one place that holds the rule of SPEC-011 "Visible timecodes". The writer and the
validator both call `select`, so a row can only be shown the way its indexed spans say.
"""

import re
from dataclasses import dataclass

GAP_MS = 20_000
PASSAGE_MS = 120_000
MAX_SHOWN = 3
QUALIFIER_ORDER = ("actor", "due", "condition", "scope", "attribution")
# A fact row ranks its other fields in index field order (SPEC-020); its primary field is `statement`, or for an
# identity row the one value field it shows.
FACT_RANK = ("title", "force", "target", "value", "amount", "date", "author", "period", "party", "role")
IDENTITY_PRIMARY = ("title", "author", "date", "period", "party")
LABEL = re.compile(r"\[[0-9]+:[0-5][0-9]:[0-5][0-9]–[0-9]+:[0-5][0-9]:[0-5][0-9]\]\(#speech-s[1-9][0-9]*\)")
LABELS = re.compile(rf"{LABEL.pattern}(?: {LABEL.pattern}){{0,{MAX_SHOWN - 1}}}")


@dataclass(frozen=True)
class Passage:
    first: int  # ordinal of the first reached segment
    last: int  # ordinal of the last reached segment
    reached: tuple[int, ...]


@dataclass(frozen=True)
class Selection:
    reached: tuple[int, ...]
    passages: tuple[Passage, ...]
    shown: tuple[Passage, ...]


def _clock(seconds):
    minutes, s = divmod(seconds, 60)
    h, m = divmod(minutes, 60)
    return f"{h}:{m:02}:{s:02}"


def passages(reached, timeline):
    """Join reached segments at gaps of at most 20 s inside passages of at most 120 s."""
    result = []
    current = []
    for ordinal in reached:
        if current:
            previous_end = timeline[current[-1] - 1][1]
            start, end = timeline[ordinal - 1]
            if (start - previous_end <= GAP_MS
                    and end - timeline[current[0] - 1][0] <= PASSAGE_MS):
                current.append(ordinal)
                continue
            result.append(Passage(current[0], current[-1], tuple(current)))
        current = [ordinal]
    if current:
        result.append(Passage(current[0], current[-1], tuple(current)))
    return tuple(result)


def select(fields, ordinal_of, timeline, *, outcome, rank=QUALIFIER_ORDER):
    """Return the passages of a row and the at most three of them that are shown.

    `fields` maps a field name to the span IDs of its joined records (keywords flattened);
    `ordinal_of` maps a span ID to its segment ordinal; `timeline` lists `(start_ms, end_ms)`
    by ordinal. The primary field is `statement` (Brief and Outcomes) or `description`
    (Contents) and always has spans. Only an outcome row ranks its qualifier fields.
    """
    primary = ("statement" if "statement" in fields else "description" if "description" in fields
               else next(name for name in IDENTITY_PRIMARY if name in fields))
    if not fields.get(primary):
        raise ValueError("row without primary spans")
    reached = tuple(sorted({ordinal_of[span] for ids in fields.values() for span in ids}))
    found = passages(reached, timeline)
    home = {ordinal: number for number, passage in enumerate(found) for ordinal in passage.reached}
    main = {span: home[ordinal_of[span]] for span in fields[primary]}
    weight = {}
    for span, number in main.items():
        weight.setdefault(number, set()).add(span)
    candidates = [max(weight, key=lambda number: (len(weight[number]), -number)), max(weight)]
    if outcome:
        candidates.extend(home[ordinal_of[min(fields[name])]]
                          for name in rank if name != primary and fields.get(name))
    candidates.append(min(weight))
    chosen = []
    for number in candidates:
        if len(chosen) < MAX_SHOWN and number not in chosen:
            chosen.append(number)
    return Selection(reached, found, tuple(found[number] for number in sorted(chosen)))


def render(shown, timeline):
    """Render chosen passages as `[H:MM:SS–H:MM:SS](#speech-sN)` separated by single spaces."""
    labels = []
    for passage in shown:
        start = timeline[passage.first - 1][0] // 1000
        end = -(-timeline[passage.last - 1][1] // 1000)
        labels.append(f"[{_clock(start)}–{_clock(end)}](#speech-s{passage.first})")
    return " ".join(labels)


def derive(bindings, ordinal_of, timeline, *, outcome, rank=QUALIFIER_ORDER):
    """Select and render the timecodes of a row from its guide bindings (keywords nested)."""
    fields = {name: [span for item in ids for span in item] if name == "keywords" else ids
              for name, ids in bindings.items()}
    selection = select(fields, ordinal_of, timeline, outcome=outcome, rank=rank)
    return selection, render(selection.shown, timeline)
