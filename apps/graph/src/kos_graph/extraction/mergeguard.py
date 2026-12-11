"""The merge guard (SPEC-069, amendment 28): a model's pick of a known object is taken only when the item's quote names it.

Pure functions, no store and no log. `stands` says whether one form of an object stands in a quote; `grounded` says whether a name's words are in a text (amendment 29); `refuses` says whether a
pick is refused: the item's name has no key of the object's forms (the rule layer's own evidence, exemption (a)) and no form
stands in the quote. The caller decides the other exemptions (the owner by name, `M-REC`, objects this run made, the fill).

A form stands in a quote when its words, in order, match consecutive words of the quote, both normalised as step 7 normalises. A
form word matches a quote word when they are equal, or, by the ending tolerance, when the form word holds no digit, the quote word
begins with the form word less its last `ending` characters (never fewer than 3 kept; a word of 3 characters or fewer is kept
whole) and is at most `ending` characters longer. With `ending=0` the words must be equal.
"""

from __future__ import annotations

import unicodedata

from kos_graph.extraction.normalize import keys_of, normalise

MERGE_ENDING = 2
MIN_KEPT = 3


def _has_digit(word: str) -> bool:
    return any(unicodedata.category(ch) == "Nd" for ch in word)


def _word_matches(form_word: str, quote_word: str, ending: int) -> bool:
    if form_word == quote_word:
        return True
    if ending <= 0 or _has_digit(form_word):
        return False
    kept = form_word if len(form_word) <= MIN_KEPT else form_word[:max(MIN_KEPT, len(form_word) - ending)]
    return quote_word.startswith(kept) and len(quote_word) <= len(form_word) + ending


def _words(text: str) -> list:
    return [w for w in normalise(text or "").split(" ") if w]


def stands(form: str, quote: str, ending: int = MERGE_ENDING) -> bool:
    """Whether the form's words match consecutive words of the quote, in order. A form with no word never stands; a quote with no
    word holds no form."""
    form_words, quote_words = _words(form), _words(quote)
    if not form_words or len(form_words) > len(quote_words):
        return False
    return any(all(_word_matches(f, q, ending) for f, q in zip(form_words, quote_words[start:start + len(form_words)]))
               for start in range(len(quote_words) - len(form_words) + 1))


def has_key_of(item_name: str, forms) -> bool:
    """Exemption (a): the name's normalised or Latin key is that of one of the forms. An empty key is no key."""
    norm, latin = keys_of(item_name)
    if not norm:
        return False
    for form in forms:
        form_norm, form_latin = keys_of(form)
        if form_norm and (norm == form_norm or (latin and latin == form_latin)):
            return True
    return False


def grounded(name: str, text: str, ending: int = MERGE_ENDING) -> bool:
    """SPEC-069 amendment 29: whether every word of the name matches some word of the text, in any order and at any place, by `stands`'s word
    rule (equal, or the ending tolerance). A name with no word is not grounded. No Latin key is used: a name in another script than the text
    is not grounded."""
    words = _words(name)
    if not words:
        return False
    held = _words(text)
    present = set(held)
    return all(w in present or any(_word_matches(w, q, ending) for q in held) for w in words)


def _texts(quote) -> list:
    """A quote, or (SPEC-069 amendment 39) the list of texts a check reads for it: the quote as written and its plain view's pieces."""
    return [quote] if isinstance(quote, str) or quote is None else list(quote)


def stands_in(form: str, quote, ending: int = MERGE_ENDING) -> bool:
    """`stands` in the quote or in any of the texts given for it."""
    return any(stands(form, q, ending) for q in _texts(quote))


def refuses(item_name: str, quote, forms, ending: int = MERGE_ENDING, text: str | None = None) -> bool:
    """True when the name has no key of the forms and no form stands in the quote. With `text` (amendment 29) exemption (a) holds only when
    the name is also grounded in the text; otherwise the quote test decides. With `text=None` this is revision 1's answer. `quote` may be
    the list `quotes.check_texts` gives (amendment 39): a form standing in any of them counts."""
    forms = list(forms)
    if has_key_of(item_name, forms) and (text is None or grounded(item_name, text, ending)):
        return False
    return not any(stands_in(form, quote, ending) for form in forms)


def one_word(form: str) -> bool:
    """SPEC-069 amendment 29, revision 2: whether the form has exactly one word, as `stands` splits words (normalised, then split on spaces)."""
    return len(_words(form)) == 1


def shares_word(f: str, w: str, ending: int = MERGE_ENDING) -> bool:
    """Whether two normalised words match for the weak-form rule (amendment 29, revision 2, reading): they are equal, or `f` holds no digit,
    one of the two begins with the whole of the other, the shorter has at least `MIN_KEPT` characters, and the longer is at most `ending`
    characters longer. Unlike `stands`, no letter is cut from the end of `f`: "агент" matches "агента", "марат" does not match "мария"."""
    if f == w:
        return True
    if not f or not w or ending <= 0 or _has_digit(f):
        return False
    short, long_ = (f, w) if len(f) <= len(w) else (w, f)
    return len(short) >= MIN_KEPT and long_.startswith(short) and len(long_) - len(short) <= ending


def evidence(item_name: str, quote: str, forms, ending: int = MERGE_ENDING, text: str | None = None) -> list:
    """SPEC-069 amendment 29, revision 2: the forms on which a pick passes the guard, in the order given: each form whose key the name has,
    when exemption (a) holds (the name is grounded in `text`, or `text` is None), and each form that stands in the quote. `refuses(...)` is
    `not evidence(...)`."""
    forms = list(forms)
    exempt = text is None or grounded(item_name, text, ending)
    return [f for f in forms if (exempt and has_key_of(item_name, [f])) or stands_in(f, quote, ending)]


def anchored(form: str, forms, ending: int = MERGE_ENDING) -> bool:
    """SPEC-069 amendment 33: whether a one-word `form` is held in a fuller name: some form of `forms` has two or more words and one of its words
    matches the form's word by `shares_word`. A form of more or fewer than one word is never anchored; an empty list anchors nothing. The caller
    passes the known object's strong forms only (a hint form never anchors)."""
    words = _words(form)
    if len(words) != 1:
        return False
    for other in forms:
        held = _words(other)
        if len(held) >= 2 and any(shares_word(words[0], w, ending) for w in held):
            return True
    return False
