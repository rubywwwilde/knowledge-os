"""The bar a Concept must meet to be written (SPEC-074 Amendment 5; product decision DEC-384, "Concept decided after the research").

A Concept is written only when the text names it as a term and either (a) explains it in a quoted sentence, or (b) uses it as a
term in two or more units of the note. Code checks both by the form of the text, with no word lists:

- (a) "explained": one sentence of the found quote holds the term (its name or an alias) in a *defining position* and has at
  least three words more than the term. A defining position is: at the start of the sentence, after at most one article
  (`the`, `a`, `an`); or directly followed by a dash, a colon, an opening parenthesis, or a comma and an article (an
  apposition); or set off in quotation marks or Markdown emphasis.
- (b) "used": at least two units of the note hold the term *as a term*: in a defining position, set off, capitalised in the
  middle of a sentence, or foreign by its form (another script than its sentence's, Latin letters with diacritics, or a
  transliteration mark inside the word).

Heading lines count neither as an explaining quote nor toward a unit. A word matches a form's word by `normalize.py`'s keys: the
normalised key, the Latin key, or the stem (an inflected Cyrillic form). An item that meets neither condition stays in the draft as
a `candidate`, dropped `concept_bar`, and is not written. The check applies to `concept` and the types under it, when the registry
has them.
"""

from __future__ import annotations

import re
import unicodedata

from kos_graph.extraction import normalize

ROOT = "concept"
MIN_UNITS = 2
MIN_MORE_WORDS = 3
REASON = "concept_bar"
CANDIDATE = "candidate"
ARTICLES = ("the", "a", "an")
OPENERS = "«“„\"‘*_"
CLOSERS = "»”\"’*_"
TRANSLITERATION_MARKS = "ʼʻ"
_PARAGRAPHS = re.compile(r"\n\s*\n")
_HEADING = re.compile(r"^\s{0,3}#")
_WORD = re.compile(r"[^\W_]+(?:[\'’ʼʻ][^\W_]+)*")
_AFTER_DEFINING = re.compile(r"^\s*(?:[—–:(]|-\s|,\s*(?:the|a|an)\s)", re.IGNORECASE)
_LEAD = " \t-•+>" + OPENERS


def applies(registry, type_key) -> bool:
    """Whether an item of this type is held to the bar: the registry has `concept` and the type is it or under it."""
    if registry is None or ROOT not in registry.object_types or type_key not in registry.object_types:
        return False
    return registry.is_a(type_key, ROOT)


# ---- the text's form -------------------------------------------------------------------------------------------------------

def body(text: str | None) -> str:
    """The text without its heading lines."""
    return "\n".join(line for line in (text or "").split("\n") if not _HEADING.match(line))


def _same_word(token: str, form_word: str) -> bool:
    n = normalize.normalise(token)
    return (n == form_word or normalize.latin_key(n) == normalize.latin_key(form_word)
            or normalize.stem_word(n) == normalize.stem_word(form_word))


def occurrences(sentence: str, forms) -> list:
    """`(start, end)` character spans of the sentence where one of the forms stands, word by word."""
    tokens = [(m.start(), m.end(), m.group(0)) for m in _WORD.finditer(sentence)]
    spans = []
    for form in forms:
        words = normalize.normalise(form or "").split(" ")
        if not words or words == [""]:
            continue
        for i in range(len(tokens) - len(words) + 1):
            if all(_same_word(tokens[i + j][2], w) for j, w in enumerate(words)):
                spans.append((tokens[i][0], tokens[i + len(words) - 1][1]))
    return spans


def _at_start(sentence: str, start: int) -> bool:
    lead = sentence[:start].strip(_LEAD).strip().lower()
    return lead == "" or lead.strip(OPENERS) in ARTICLES


def _set_off(sentence: str, start: int, end: int) -> bool:
    return start > 0 and end < len(sentence) and sentence[start - 1] in OPENERS and sentence[end] in CLOSERS


def defining(sentence: str, start: int, end: int) -> bool:
    """The term at `start:end` stands where a definition puts it."""
    if _at_start(sentence, start) or _set_off(sentence, start, end):
        return True
    return bool(_AFTER_DEFINING.match(sentence[end:].lstrip(CLOSERS)))


def _script(text: str) -> str | None:
    counts: dict = {}
    for ch in text:
        if ch.isalpha():
            name = unicodedata.name(ch, "").split(" ")[0]
            counts[name] = counts.get(name, 0) + 1
    return max(counts, key=counts.get) if counts else None


def _foreign(sentence: str, start: int, end: int) -> bool:
    word = sentence[start:end]
    if any(mark in word for mark in TRANSLITERATION_MARKS):
        return True
    if _script(word) != _script(sentence):
        return True
    return _script(word) == "LATIN" and any(unicodedata.combining(c) for c in unicodedata.normalize("NFD", word))


def term_like(sentence: str, start: int, end: int) -> bool:
    """The occurrence is used as a term by its form."""
    if defining(sentence, start, end) or _foreign(sentence, start, end):
        return True
    return sentence[start].isupper()            # capitalised in the middle of a sentence (the start is a defining position)


def sentences(text: str) -> list:
    return normalize.sentences(body(text))


def explains(quote: str, forms) -> bool:
    """Condition (a): one sentence of the quote holds the term in a defining position and says at least `MIN_MORE_WORDS` words more."""
    for sentence in sentences(quote):
        size = len(normalize.normalise(sentence).split(" "))
        for start, end in occurrences(sentence, forms):
            words = len(normalize.normalise(sentence[start:end]).split(" "))
            if size >= words + MIN_MORE_WORDS and defining(sentence, start, end):
                return True
    return False


def used_in(unit: str, forms) -> bool:
    """Condition (b)'s test of one unit: a sentence outside its headings holds the term as a term."""
    return any(term_like(sentence, start, end) for sentence in sentences(unit) for start, end in occurrences(sentence, forms))


def holds(text: str, forms) -> bool:
    """Whether a sentence of the text, outside its headings, holds one of the forms (in any position)."""
    return any(occurrences(sentence, forms) for sentence in sentences(text))


def in_heading_only(quote: str, units: list) -> bool:
    """The quote lies in a heading line of the note and nowhere in its body."""
    flat = " ".join((quote or "").split())
    if not flat:
        return False
    headings = " ".join(line for unit in units for line in unit.split("\n") if _HEADING.match(line))
    bodies = " ".join(" ".join(body(unit).split()) for unit in units)
    return flat in " ".join(headings.split()) and flat not in bodies


def unit_texts(eligible, fragments) -> list:
    """The text of each of the note's units inside its eligible text: a reader's fragment (its `unit`, else `fragment:<id>`) cut to the
    eligible runs it overlaps; a run that no fragment covers is a unit of its own."""
    pieces: dict = {}
    for segment in eligible.segments:
        data = segment.text.encode("utf-8")
        lo, hi = segment.byte_lo, segment.byte_lo + len(data)
        covered = False
        for fragment in fragments or []:
            a, b = max(lo, fragment["start"]), min(hi, fragment["end"])
            if a < b:
                label = fragment.get("unit") or f"fragment:{fragment['id']}"
                pieces.setdefault(label, []).append(data[a - lo:b - lo].decode("utf-8", "ignore"))
                covered = True
        if not covered:
            pieces.setdefault(f"run:{lo}", []).append(segment.text)
    return [" ".join(parts) for parts in pieces.values()]


def paragraph_units(text: str | None) -> list:
    """A fill has the stored eligible text only, not the reader's fragments: its units are the text's paragraphs (blank-line separated)."""
    return [p for p in _PARAGRAPHS.split(text or "") if p.strip()]


def measure(item: dict, units: list) -> dict:
    """`{"basis": "explained" | "used" | None, "units": n}` of one object item; `units` counts the units that use the term as a term."""
    forms = [item["name"], *item.get("aliases", [])]
    quote = item.get("quote_at_range") or item.get("quote") or ""
    count = sum(1 for unit in units if used_in(unit, forms))
    if item.get("quote_found") and not in_heading_only(quote, units) and explains(quote, forms):
        basis = "explained"
    elif count >= MIN_UNITS:
        basis = "used"
    else:
        basis = None
    return {"basis": basis, "units": count}


def apply(items: list, units: list, registry) -> dict:
    """Holds every live Concept object item with a found quote to the bar: it keeps `bar` beside it; one that fails becomes a
    `candidate`, dropped `concept_bar`. Returns the counts (all 0 when the registry has no Concept)."""
    counts = {"concepts": 0, "explained": 0, "used": 0, "candidates": 0}
    for item in items:
        if item["kind"] != "object" or item.get("dropped") or not item.get("quote_found") or not applies(registry, item["type"]):
            continue
        bar = measure(item, units)
        item["bar"] = bar
        counts["concepts"] += 1
        if bar["basis"] is None:
            item["dropped"], item["decision"], item["layer"] = REASON, CANDIDATE, "none"
            counts["candidates"] += 1
        else:
            counts[bar["basis"]] += 1
    return counts


def log_counts(log, run: str, counts: dict) -> None:
    if counts["concepts"]:
        log.event(7, "match", "CONCEPT_BAR_CHECKED", run=run, **counts)
