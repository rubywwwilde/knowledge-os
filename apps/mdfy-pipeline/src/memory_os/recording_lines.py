"""In the description of a recording, a sentence that names a person gives way to the recording's own lines, because the
transcript does not show who speaks. No list of words, names or languages. The answers' twin is `apps/server/src/RecordingLines.ts`."""
import html
import re
import unicodedata
from functools import lru_cache
from math import ceil

SUMMARY_MAX_V2 = 400         # the same number as in harness_passes.py, which imports this file

WORD = re.compile(r"[^\W_]+")
_DIGIT = re.compile(r"\d")


def _nfc(text):
    return unicodedata.normalize("NFC", html.unescape(text))


def _fold(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c)[0] != "M")


@lru_cache(maxsize=8192)
def _words(row):
    """The folded words of a row, folded once however many sentences are compared with it."""
    return frozenset(_fold(w) for w in WORD.findall(row))


def _inner(text):
    """Words with a capital first letter that open neither the text nor a sentence of it."""
    opens = lambda m: re.sub(r"[^\w.!?…]+$", "", text[:m.start()])[-1:] in ("", *".!?…")
    return [m[0] for m in WORD.finditer(text) if m[0][0].isupper() and not m[0].isupper() and not _DIGIT.search(m[0]) and not opens(m)]


def _is_name(word, names):
    return not word[0].islower() and not _DIGIT.search(word) and any(
        _fold(word).startswith(name[:2 if len(name) <= 3 else max(3, ceil(len(name) / 2))]) for name in map(_fold, names))


def _same(a, b):
    n = max(3, ceil(max(len(a), len(b)) / 2))
    return a == b or min(len(a), len(b)) >= n and a[:n] == b[:n] and not _DIGIT.search(a + b)


def _closest(text, rows, among, mentions, most, room=None):
    """The rows that hold most of the text's own words: two at least, each next one two that no earlier row holds."""
    left = {_fold(w) for w in WORD.findall(text) if (len(w) > 2 or w.isdigit()) and not _is_name(w, mentions)}
    held = {i: {w for w in left if any(_same(w, x) for x in _words(rows[i]))} for i in among}
    chosen = []
    while held and len(chosen) < most:
        best = max(held, key=lambda i: len(held[i] & left))
        if len(held[best] & left) < 2:
            break
        left -= held.pop(best)
        if room is None or len(rows[best]) + 5 <= room:
            chosen.append(best)
            room = room and room - len(rows[best]) - 5
    return sorted(chosen)


def names_person(text, names):
    """Whether a sentence names a person: a capital inside it, or a word that opens as a known name does."""
    return bool(_inner(text)) or any(_is_name(w, names) for w in WORD.findall(text))


def lines_near(text, rows, among, mentions):
    """The rows the sentence is made from: the closest two with the row before and after each, in order."""
    return sorted({j for i in _closest(text, rows, among, mentions, 2) for j in (i - 1, i, i + 1) if 0 <= j < len(rows)})


def own_lines(plan, fields):
    """The fields to write in the note's header, and how many sentences became lines. `fields` itself is not changed: the next
    review reads the model's own words."""
    rows = [" ".join(_nfc(plan.source[a:b].decode()).split()) for a, b in plan.eligible]
    mentions = [w for row in fields.get("mentions", ()) for w in WORD.findall(_nfc(row["name"])) if len(w) > 1]
    names = [*mentions, *(w for row in rows for w in _inner(row))]
    # " … " parts lines that are not neighbours in the recording: something was said between them.
    quoted = lambda chosen: "".join((" " if i - 1 in chosen else " … ") + f"“{rows[i]}”" for i in chosen).lstrip(" …")
    out, count = {key: value for key, value in fields.items() if key != "author"}, 0
    for group in ("summary_points", "outcomes"):
        for at, item in enumerate(fields.get(group, ())):
            item = {key: value for key, value in item.items() if key != "actor"}
            if names_person(text := _nfc(item["statement"]), names):
                drawn = [i for i, (a, b) in enumerate(plan.eligible) if any(a < y and x < b for x, y in item.get("at", [[0, len(plan.source)]]))]
                item["statement"], count = quoted(lines_near(text, rows, drawn, mentions) or drawn[:3]), count + 1
            out[group] = [*out[group][:at], item, *out[group][at + 1:]]
    if names_person(text := _nfc(fields["summary"]), names):
        chosen = _closest(text, rows, range(len(rows)), mentions, len(rows), SUMMARY_MAX_V2 + 3)
        out["summary"], count = quoted(chosen) or f"“{rows[0][:SUMMARY_MAX_V2 - 3]}…”", count + 1
        out.pop("summary_from", None)
    return out, count
