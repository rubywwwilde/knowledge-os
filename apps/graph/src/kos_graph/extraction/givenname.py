"""SPEC-069 amendment 38: a person named by a given name alone joins the one known person whose full name holds it.

An object item of a person type and a known person (never the owner) form a *given-name pair* when one side is one word S and the other
a strong form F of two to four words, and:

- (a) S is the given name by key only (normalised or Latin, never the stem key): for an item S, S equals K's stored `given_key`; for an
  item F, the item's own `given` and K's `given_key` both equal S. A known person with no `given_key` forms no pair. Two scripts pass
  only through the script guard. Word order is not used; a bare surname never joins (`surname` is the backstop).
- (b) one full name in the store: exactly one known person (the trashed and the owner included) has a strong form of two or more words
  holding the word, and at most one bare one-word S exists (the owner counted too). The owner is counted, never paired: when he is the
  one holder, the rule reaches no one (review R5-1, B-1);
- (c) one full name in the note: no other person item of the answer holds the word beside another word, and in the eligible text a
  capitalised word next to it is F's other word (a sentence's first word before it that the note also writes in lower case is not
  counted);
- (d) the item's quote holds its name.

The function returns the known objects the rule reaches and, when a pair was considered and a condition failed, why.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from kos_graph.extraction import mergeguard, quotes, scriptguard
from kos_graph.extraction.normalize import latin_key, normalise

MIN_WORDS, MAX_WORDS = 2, 4
REFUSALS = ("no_given", "given_mismatch", "second_full_name_in_store", "second_full_name_in_note", "bare_forms", "script", "surname")
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)
_SENTENCE_END = re.compile(r"[.!?\n]\s*$")


@dataclass
class Person:
    object_id: str
    name: str
    forms: list            # strong forms, the name first
    given_key: str | None
    owner: bool = False


def _keys(word: str) -> tuple:
    n = normalise(word)
    return n, latin_key(n)


def same_word(a: str, b: str) -> bool:
    """Equal by the normalised or the Latin key (never the stem key)."""
    an, al = _keys(a)
    bn, bl = _keys(b)
    return bool(an) and (an == bn or (bool(al) and al == bl))


def words(text: str) -> list:
    return [w for w in normalise(text).split(" ") if w]


def holds_word(form: str, word: str) -> bool:
    return any(same_word(w, word) for w in words(form))


def check_given(item: dict, is_person: bool) -> None:
    """Code's check of the item's `given`: kept only on a person item and when it equals one word of the name by the normalised key;
    otherwise it is dropped and the item records `given_invalid`."""
    if "given" not in item:
        return
    given = item["given"]
    ok = is_person and isinstance(given, str) and normalise(given) and normalise(given) in words(item["name"]) \
        and len(normalise(given).split(" ")) == 1
    if not ok:
        item.pop("given")
        item["given_invalid"] = True


def given_key_of(item: dict) -> str | None:
    given = item.get("given")
    return normalise(given) if isinstance(given, str) and normalise(given) else None


def _full(p: Person) -> list:
    return [f for f in p.forms if MIN_WORDS <= len(words(f)) <= MAX_WORDS]


def _bare(p: Person, word: str) -> bool:
    return any(len(words(f)) == 1 and same_word(f, word) for f in p.forms)


def _is_surname(persons: list, word: str) -> bool:
    """The word is the last word of a strong form of a known person and not that person's given name."""
    for p in persons:
        if p.given_key is not None and same_word(p.given_key, word):
            continue
        if any(len(words(f)) >= MIN_WORDS and same_word(words(f)[-1], word) for f in p.forms):
            return True
    return False


def _lower_elsewhere(text: str, word: str) -> bool:
    return any(m.group(0) == m.group(0).lower() and normalise(m.group(0)) == normalise(word) for m in _WORD.finditer(text))


def _note_refuses(text: str | None, answer_items: list, item: dict, word: str, full: str) -> bool:
    """(c): another full name holding the word in the note's answer or text."""
    full_keys = normalise(full)
    for other in answer_items:
        if other is item:
            continue
        ws = words(other["name"])
        if len(ws) >= MIN_WORDS and holds_word(other["name"], word) and normalise(other["name"]) != full_keys:
            return True
    if not text:
        return False
    others = [w for w in words(full) if not same_word(w, word)]
    # amendment 39 (R5-N3): the scan reads the plain view of the eligible text, marks removed and hard boundaries kept, so a bold
    # `**Алия** Сапарова` counts and two list items or table rows never read as neighbours
    return any(_piece_refuses(piece, text, word, others) for piece in quotes.plain_pieces(text, cells=False))


def _piece_refuses(piece: str, text: str, word: str, others: list) -> bool:
    tokens = list(_WORD.finditer(piece))
    for i, token in enumerate(tokens):
        if not same_word(token.group(0), word):
            continue
        for j in (i - 1, i + 1):
            if not 0 <= j < len(tokens):
                continue
            near = tokens[j]
            gap = piece[min(token.end(), near.end()):max(token.start(), near.start())]
            if gap != " ":
                continue
            w = near.group(0)
            if len(w) < 2 or not w[0].isupper():
                continue
            if any(same_word(w, o) for o in others):
                continue
            if j == i - 1:
                before = piece[:near.start()]
                if (not before.strip() or _SENTENCE_END.search(before)) and _lower_elsewhere(text, w):
                    continue                    # a sentence's first word the note also writes in lower case
            return True
    return False


def hits(item: dict, persons: list, *, text: str | None, answer_items: list) -> tuple:
    """`(known object IDs the rule reaches, refusal reason or None)` for a person object item. `persons` are the known persons with
    their strong forms and `given_key`, the owner marked (never paired); `answer_items` are the answer's person object items."""
    name = item["name"]
    ws = words(name)
    # The owner is counted in (b) and in the bare forms like any known person, and is never a pair's target (R5-1 B-1).
    quote = quotes.check_texts(item)            # amendment 39: (d) reads the plain view of a marks quote too
    found, refused = [], None

    def refuse(reason):
        nonlocal refused
        if refused is None:
            refused = reason

    if len(ws) == 1:                                            # N = S: K holds a full form F with the word
        word = ws[0]
        full = [p for p in persons if any(holds_word(f, word) for f in _full(p))]
        if not full:
            return [], None
        if _is_surname(persons, word):
            return [], "surname"
        if len(full) > 1:
            return [], "second_full_name_in_store"
        k = full[0]
        if k.owner:
            return [], None                     # his given name joins him only through a recorded alias (DEC-384, round 3, answer 1)
        if k.given_key is None:
            return [], "no_given"
        if not same_word(k.given_key, word):
            return [], "given_mismatch"
        bare = [p for p in persons if p is not k and _bare(p, word)]
        if len(bare) > 1:
            return [], "bare_forms"
        f = next(f for f in _full(k) if holds_word(f, word))
        if scriptguard.scripts_differ(name, f) and not scriptguard.passes(name, k.name, k.forms):
            return [], "script"
        if _note_refuses(text, answer_items, item, word, f):
            return [], "second_full_name_in_note"
        if not mergeguard.stands_in(name, quote):
            return [], None
        found.append(k.object_id)
        return found, None
    if not MIN_WORDS <= len(ws) <= MAX_WORDS:
        return [], None
    # N = F: a bare known person K whose one-word form is a word of F
    if any(normalise(f) == normalise(name) for p in persons for f in _full(p)):
        return [], None        # F is known exactly: the base rule enriches onto that person, a bare duplicate beside it notwithstanding (R5-1 S-1)
    for word in ws:
        bare = [p for p in persons if _bare(p, word) and not any(len(words(f)) >= MIN_WORDS for f in p.forms)]
        if not bare:
            continue
        given = item.get("given")
        if not given:
            refuse("no_given")
            continue
        if not same_word(given, word):
            refuse("surname" if _is_surname(persons, word) else "given_mismatch")
            continue
        if _is_surname(persons, word):
            refuse("surname")
            continue
        others = [p for p in persons if p not in bare and any(holds_word(f, word) for f in _full(p))]
        if others:
            refuse("second_full_name_in_store")
            continue
        if len(bare) > 1:
            refuse("bare_forms")
            continue
        k = bare[0]
        if k.owner:
            continue                            # counted, never a target
        if k.given_key is None:
            refuse("no_given")
            continue
        if not same_word(k.given_key, word):
            refuse("given_mismatch")
            continue
        if scriptguard.scripts_differ(name, k.name) and not scriptguard.passes(name, k.name, k.forms):
            refuse("script")
            continue
        if _note_refuses(text, answer_items, item, word, name):
            refuse("second_full_name_in_note")
            continue
        if not mergeguard.stands_in(name, quote):
            continue
        found.append(k.object_id)
    if found:
        return list(dict.fromkeys(found)), None
    return [], refused
