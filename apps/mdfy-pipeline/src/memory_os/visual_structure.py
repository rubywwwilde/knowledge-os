"""Check a page model's structured picture answer against the picture's own transcription.

Pure code, no model and no I/O. Everything shown in a note comes from the transcription: the answer is
only a proposal that this module accepts, trims or refuses. See SPEC-014, "Amended for picture kinds".
"""

import re
import unicodedata
from dataclasses import dataclass, field

from .visual_evidence import MAX_PAGE_ANSWER, _valid_text

KINDS = ("diagram", "callouts", "chart", "scene", "text")
DIRECTIONS = ("forward", "both", "none")
KEYS = ("kind", "summary", "prose", "nodes", "edges", "callouts", "chart")
MAX_NODES, MAX_EDGES, MAX_CALLOUTS, MAX_CATEGORIES, MAX_SERIES, MAX_VALUES = 64, 128, 200, 64, 8, 64
_REMOVED = {"­", "​", "﻿"}
_DASHES = {chr(code) for code in range(0x2010, 0x2016)} | {"−", "﹘", "﹣", "－"}
_FILLER = set(" .):-|;,*+")
_LINE_BREAKS = {"\n", "\r", "\x0b", "\x0c", "\x85"}


def validate_structure_shape(answer) -> None:
    """The closed schema: every key present, types, lengths and counts. Raises ValueError."""
    def text(value, limit, multiline=False):
        if not _valid_text(value, limit, multiline=multiline):
            raise ValueError("invalid_structure")

    def records(value, limit, fields):
        if type(value) is not list or len(value) > limit:
            raise ValueError("invalid_structure")
        for record in value:
            if type(record) is not dict or record.keys() != fields.keys():
                raise ValueError("invalid_structure")
            for key, size in fields.items():
                if size is bool:
                    if type(record[key]) is not bool:
                        raise ValueError("invalid_structure")
                elif isinstance(size, tuple):
                    if record[key] not in size:
                        raise ValueError("invalid_structure")
                else:
                    text(record[key], size)

    if type(answer) is not dict or answer.keys() != set(KEYS) or answer["kind"] not in KINDS:
        raise ValueError("invalid_structure")
    text(answer["summary"], 300)
    text(answer["prose"], 4000, multiline=True)
    records(answer["nodes"], MAX_NODES, {"id": 32, "label": 200, "group": 200})
    records(answer["edges"], MAX_EDGES, {"from": 32, "to": 32, "label": 120, "direction": DIRECTIONS})
    records(answer["callouts"], MAX_CALLOUTS, {"number": 8, "name": 200, "drawn": bool})
    chart = answer["chart"]
    if type(chart) is not dict or chart.keys() != {"unit", "categories", "series"}:
        raise ValueError("invalid_structure")
    text(chart["unit"], 40)
    if type(chart["categories"]) is not list or len(chart["categories"]) > MAX_CATEGORIES:
        raise ValueError("invalid_structure")
    for category in chart["categories"]:
        text(category, 120)
    if type(chart["series"]) is not list or len(chart["series"]) > MAX_SERIES:
        raise ValueError("invalid_structure")
    for series in chart["series"]:
        if type(series) is not dict or series.keys() != {"name", "values"}:
            raise ValueError("invalid_structure")
        text(series["name"], 120)
        if type(series["values"]) is not list or len(series["values"]) > MAX_VALUES:
            raise ValueError("invalid_structure")
        for value in series["values"]:
            text(value, 40)


# ---- the match form -------------------------------------------------------------------------------

def _is_space(char: str) -> bool:
    return char in "\t\n\x0b\x0c\r\x85" or unicodedata.category(char) in ("Zs", "Zl", "Zp")


def _breaks(char: str) -> bool:
    return char in _LINE_BREAKS or unicodedata.category(char) in ("Zl", "Zp")


@dataclass
class Form:
    chars: list      # the characters after steps 1-4, with the hyphen rule of this form
    spans: list      # original (start, end) of each character
    text: str        # step 5 applied: case-folded
    index: list      # position in `chars` for each character of `text`


def _entries(source: str):
    entries, i = [], 0
    while i < len(source):
        j = i + 1
        while j < len(source) and unicodedata.combining(source[j]):
            j += 1
        for char in unicodedata.normalize("NFC", source[i:j]):
            if char not in _REMOVED:
                entries.append(("-" if char in _DASHES else char, (i, j)))
        i = j
    return entries


def build_form(source: str, *, join: bool) -> Form:
    entries, kept, i = _entries(source), [], 0
    while i < len(entries):
        char, span = entries[i]
        if char == "-" and kept and kept[-1][0].isalpha():
            k, breaks = i + 1, 0
            while k < len(entries) and _is_space(entries[k][0]):
                if _breaks(entries[k][0]) and not (entries[k][0] == "\r" and k + 1 < len(entries)
                                                   and entries[k + 1][0] == "\n"):
                    breaks += 1
                k += 1
            if breaks == 1 and k < len(entries) and entries[k][0].isalpha():
                if not join:
                    kept.append(entries[i])
                i = k
                continue
        kept.append(entries[i])
        i += 1
    chars = []
    for char, span in kept:
        if _is_space(char):
            if chars and chars[-1][0] == " ":
                chars[-1] = (" ", (chars[-1][1][0], span[1]))
            else:
                chars.append((" ", span))
        else:
            chars.append((char, span))
    while chars and chars[0][0] == " ":
        chars.pop(0)
    while chars and chars[-1][0] == " ":
        chars.pop()
    text, index = [], []
    for position, (char, _) in enumerate(chars):
        for folded in char.casefold():
            text.append(folded)
            index.append(position)
    return Form([c for c, _ in chars], [s for _, s in chars], "".join(text), index)


def match_text(source: str) -> str:
    return build_form(source, join=False).text


def transcription_forms(transcription: str | None) -> list:
    """The joined form first; the kept-hyphen form only when it differs."""
    if not transcription:
        return []
    joined, kept = build_form(transcription, join=True), build_form(transcription, join=False)
    return [joined] if joined.text == kept.text and joined.chars == kept.chars else [joined, kept]


def _boundary(char: str) -> bool:
    return unicodedata.category(char)[0] not in "LMN" and char != "_"


@dataclass
class Occurrence:
    text: str     # first occurrence, steps 1-4 of the match form, original case
    start: int    # original span of the occurrence
    end: int


def occurs(forms: list, item: str, unit: str = "", *, waive_left: bool = False) -> Occurrence | None:
    needle = match_text(item)
    if not needle:
        return None
    unit_text = match_text(unit) if unit else ""
    for form in forms:
        text, at = form.text, 0
        while True:
            start = text.find(needle, at)
            if start < 0:
                break
            end = start + len(needle)
            before = waive_left or start == 0 or _boundary(text[start - 1])
            after = end == len(text) or _boundary(text[end])
            if before and not after and unit_text and text.startswith(unit_text, end):
                after = end + len(unit_text) == len(text) or _boundary(text[end + len(unit_text)])
            if before and after:
                first, last = form.index[start], form.index[end - 1]
                return Occurrence("".join(form.chars[first:last + 1]), form.spans[first][0], form.spans[last][1])
            at = start + 1
    return None


# ---- the check ------------------------------------------------------------------------------------

NUMBER = re.compile(r"[0-9]{1,4}[^\W\d_]?|[^\W\d_]")


def _valid_number(number: str) -> bool:
    if not NUMBER.fullmatch(number):
        return False
    return not (len(number) == 1 and number.isalpha() and not number.isupper())


COUNTS = ("dropped_nodes", "dropped_edges", "dropped_labels", "dropped_callouts", "dropped_values")


@dataclass
class Checked:
    kind: str
    summary: str
    prose: str
    fallback: str = "none"           # none | structure_invalid | structure_too_small
    view: str = "prose"              # diagram | callouts | chart | prose | none
    nodes: list = field(default_factory=list)      # {id, label, group}
    edges: list = field(default_factory=list)      # {from, to, label, direction}
    groups: list = field(default_factory=list)
    callouts: list = field(default_factory=list)   # {number, name, drawn}
    categories: list = field(default_factory=list)
    series: list = field(default_factory=list)     # {name, values}
    unit: str = ""
    drops: dict = field(default_factory=lambda: dict.fromkeys(COUNTS, 0))

    @property
    def abstained(self) -> bool:
        return self.view == "prose" and not self.prose.strip()

    @property
    def counts(self) -> dict:
        return {"nodes": len(self.nodes), "edges": len(self.edges), "groups": len(self.groups),
                "callouts": len(self.callouts),
                "values": sum(bool(v) for s in self.series for v in s["values"])}


def check_structure(answer: dict, transcription: str | None) -> Checked:
    """Decide the fallback, keep only items that occur in the transcription and count what was dropped."""
    from .visual_render import render_block  # the size rule is decided after rendering

    forms = transcription_forms(transcription)
    kind = answer["kind"]
    checked = Checked(kind, answer["summary"].strip(), answer["prose"].strip())
    if kind == "scene":
        return checked
    if kind == "text":
        if forms:
            checked.view = "none"
        else:
            checked.fallback = "structure_too_small"
        return checked
    chart = answer["chart"]
    invalid = (
        (kind == "diagram" and len({n["id"] for n in answer["nodes"]}) != len(answer["nodes"]))
        or (kind == "callouts" and len({c["number"] for c in answer["callouts"]}) != len(answer["callouts"]))
        or (kind == "chart" and any(len(s["values"]) != len(chart["categories"]) for s in chart["series"])))
    if invalid:
        checked.fallback = "structure_invalid"
        return checked
    {"diagram": _check_diagram, "callouts": _check_callouts, "chart": _check_chart}[kind](answer, forms, checked)
    small = {"diagram": len(checked.nodes) < 2 or not checked.edges, "callouts": len(checked.callouts) < 2,
             "chart": not checked.counts["values"]}[kind]
    if small:
        checked.fallback = "structure_too_small"
        checked.nodes, checked.edges, checked.groups, checked.callouts = [], [], [], []
        checked.categories, checked.series, checked.unit = [], [], ""
        return checked
    checked.view = kind
    if len(render_block(checked)) > MAX_PAGE_ANSWER:
        checked.fallback, checked.view = "structure_invalid", "prose"
        checked.nodes, checked.edges, checked.groups, checked.callouts = [], [], [], []
        checked.categories, checked.series, checked.unit = [], [], ""
        checked.drops = dict.fromkeys(COUNTS, 0)
    return checked


def _check_diagram(answer, forms, checked):
    kept, removed_groups = {}, set()
    for node in answer["nodes"]:
        label = occurs(forms, node["label"])
        if label is None:
            checked.drops["dropped_nodes"] += 1
            continue
        group = ""
        if node["group"].strip():
            found = occurs(forms, node["group"])
            if found is None:
                removed_groups.add(match_text(node["group"]))
            else:
                group = found.text
        kept[node["id"]] = {"id": node["id"], "label": label.text, "group": group}
    checked.drops["dropped_labels"] += len(removed_groups)
    checked.nodes = list(kept.values())
    seen = set()
    for edge in answer["edges"]:
        if edge["from"] not in kept or edge["to"] not in kept:
            checked.drops["dropped_edges"] += 1
            continue
        label = ""
        if edge["label"].strip():
            found = occurs(forms, edge["label"])
            if found is None:
                checked.drops["dropped_labels"] += 1
            else:
                label = found.text
        ends = (edge["from"], edge["to"])
        if edge["direction"] != "forward":
            ends = tuple(sorted(ends))
        key = (*ends, edge["direction"], label)
        if key in seen:
            checked.drops["dropped_edges"] += 1
            continue
        seen.add(key)
        checked.edges.append({"from": edge["from"], "to": edge["to"], "label": label, "direction": edge["direction"]})
    for node in checked.nodes:
        if node["group"] and node["group"] not in checked.groups:
            checked.groups.append(node["group"])


def _check_callouts(answer, forms, checked):
    for callout in answer["callouts"]:
        number = callout["number"]
        if not _valid_number(number):
            checked.drops["dropped_callouts"] += 1
            continue
        found_number, found_name = occurs(forms, number), occurs(forms, callout["name"])
        if found_number is None or found_name is None:
            checked.drops["dropped_callouts"] += 1
            continue
        checked.callouts.append({"number": found_number.text, "name": found_name.text, "drawn": callout["drawn"]})


def _check_chart(answer, forms, checked):
    chart = answer["chart"]
    unit = occurs(forms, chart["unit"], waive_left=True) if chart["unit"].strip() else None
    checked.unit = unit.text if unit else ""
    rows = []
    for position, category in enumerate(chart["categories"]):
        found = occurs(forms, category)
        cells = [series["values"][position] for series in chart["series"]]
        if found is None:
            checked.drops["dropped_values"] += sum(bool(cell.strip()) for cell in cells)
            continue
        shown = []
        for cell in cells:
            hit = occurs(forms, cell, unit=chart["unit"]) if cell.strip() else None
            if cell.strip() and hit is None:
                checked.drops["dropped_values"] += 1
            shown.append(hit.text if hit else "")
        if any(shown):
            rows.append((found.text, shown))
    checked.categories = [category for category, _ in rows]
    for number, series in enumerate(chart["series"], 1):
        name = occurs(forms, series["name"]) if series["name"].strip() else None
        checked.series.append({"name": name.text if name else f"Series {number}",
                               "values": [shown[number - 1] for _, shown in rows]})


# ---- the single legend block ----------------------------------------------------------------------

@dataclass
class Merge:
    text: str
    legend_lines_merged: int = 0
    number_lines_merged: int = 0
    legend_rows_unmerged: int = 0


def merge_legend(transcription: str, rows: list) -> Merge:
    """Remove at most one legend block, and whole bare-number lines, from the transcription.

    `rows` are the table's (number, name) texts in table order.
    """
    form = build_form(transcription, join=True)
    text = form.text
    matches = []
    for order, (number, name) in enumerate(rows):
        pattern = re.escape(match_text(number)) + r" ?[.):|-]? ?" + re.escape(match_text(name))
        for found in re.finditer(pattern, text):
            start, end = found.span()
            if (start == 0 or _boundary(text[start - 1])) and (end == len(text) or _boundary(text[end])):
                matches.append((start, end, order))
    matches.sort()
    best = {}  # index -> (rows, first start, chain)
    for j, (start, end, order) in enumerate(matches):
        candidate = (1, start, [j])
        for i in range(j):
            s2, e2, o2 = matches[i]
            if o2 < order and e2 <= start and set(text[e2:start]) <= _FILLER:
                count, first, chain = best[i]
                if (count + 1, first) > candidate[:2]:
                    candidate = (count + 1, first, chain + [j])
        best[j] = candidate
    pick = None
    for j, (count, first, chain) in best.items():
        if count < 2:
            continue
        length = matches[chain[-1]][1] - first
        key = (-count, length, first)
        if pick is None or key < pick[0]:
            pick = (key, chain)
    if pick is None:
        return Merge(transcription, legend_rows_unmerged=len(rows))
    chain = pick[1]
    first, last = matches[chain[0]], matches[chain[-1]]
    a, b = form.spans[form.index[first[0]]][0], form.spans[form.index[last[1] - 1]][1]
    merged = transcription[:a] + transcription[b:]
    touched = transcription.count("\n", a, b) + 1
    numbers = {match_text(number) for number, _ in rows}

    def tokens(line):
        cleaned = "".join(" " if (c in _FILLER or _is_space(c)) else c for c in ("-" if c in _DASHES else c for c in line))
        return cleaned.split()

    prefix, suffix = transcription[:a], transcription[b:]
    joined = prefix.count("\n")
    lines = merged.split("\n")
    drop, removed = set(), 0
    for index, line in enumerate(lines):
        found = tokens(line)
        if found and all(match_text(token) in numbers for token in found):
            drop.add(index)
            removed += 1
    # A filler-only line goes only inside the block or in the run of them directly around it.
    def filler_only(index):
        return 0 <= index < len(lines) and lines[index].strip() and not tokens(lines[index])

    if not tokens(lines[joined]):
        if filler_only(joined):
            lines[joined] = ""
        if not tokens(prefix.rsplit("\n", 1)[-1]):
            up = joined - 1
            while filler_only(up):
                lines[up] = ""
                up -= 1
        if not tokens(suffix.split("\n", 1)[0]):
            down = joined + 1
            while filler_only(down):
                lines[down] = ""
                down += 1
    kept_lines = [line for index, line in enumerate(lines) if index not in drop]
    result, previous_blank = [], True
    for line in kept_lines:
        blank = not line.strip()
        if blank and previous_blank:
            continue
        result.append(line)
        previous_blank = blank
    while result and not result[-1].strip():
        result.pop()
    return Merge("\n".join(result), touched, removed, len(rows) - len(chain))
