"""How two words are compared where a name matters: a question with the objects it names (SPEC-326, B1), and a fact's text with the names that
only recordings gave (SPEC-327, B5). One comparison for both.

It is the graph module's own: `word_key` (case folded, combining marks dropped), equal or alike by `prefix_match` (a common start and a short
rest), and between a Cyrillic and a Latin word the module's fixed Latin projection. A word key is no stem: a word that changes near its start,
one of fewer than four letters with an ending, and words of a script written without spaces are met only as they stand.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable


class Keys:
    """The word keys of the graph module `normal`, with the limits of the prefix match. A word is `((script, key), projection)`."""

    def __init__(self, normal, **limits: int) -> None:
        self.normal, self.limits, self.minimum = normal, limits, max(limits["minimum"], 0)
        self.made: dict[str, tuple] = {}
        self.pieces: dict[str, tuple[str, ...]] = {}

    def of(self, word: str) -> tuple:
        made = self.made.get(word)
        if made is None:
            key = self.normal.word_key(word)
            script = next((unicodedata.name(char, "?").split(" ")[0] for char in key if char.isalpha()), "-")
            # a projection only to compare words of two different scripts; any other script has none
            made = self.made[word] = (script, key), (self.normal.latin_key(key) or None) if script in ("CYRILLIC", "LATIN") else None
        return made

    def closeness(self, one: tuple, other: tuple) -> tuple | None:
        """How two words meet: `(2, n)` for an equal key, `(1, n)` for the prefix match with its common start, else None. Inside one script only
        the word keys are compared. Between two different scripts only the Latin projections are, so no letter is loosened (doubled letters, y
        and i) between words of the same script."""
        (script, a), projected = one
        (other_script, b), other_projected = other
        if script != other_script:
            a, b = projected, other_projected
            if not a or not b:
                return None
        if a == b:
            return 2, len(a)
        if not self.normal.prefix_match(a, b, **self.limits):
            return None
        return 1, next((n for n, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))

    def words(self, text: str) -> list[tuple]:
        """The words of a text in order. A sign inside a word (`|`, `=`) separates like punctuation, which `normalise` has made a space."""
        found = []
        for word in self.normal.normalise(text).split(" "):
            pieces = self.pieces.get(word)
            if pieces is None:
                pieces = self.pieces[word] = (word,) if word.isalnum() else tuple(
                    "".join(" " if unicodedata.category(char)[0] == "S" else char for char in word).split())
            found.extend(map(self.of, pieces))
        return found


class Words:
    """A set of words to look a word up in, without a comparison with each of them."""

    def __init__(self, keys: Keys, words: Iterable[tuple]) -> None:
        self.keys, self.starts, self.exact = keys, {}, {}
        for word in dict.fromkeys(words):
            (script, key), projected = word
            self.exact[word[0]] = word
            for start in {(script, key[:keys.minimum]), ("projected", (projected or "")[:keys.minimum])}:
                self.starts.setdefault(start, []).append(word)
        self.met: dict[tuple, list[tuple]] = {}

    def all(self, word: tuple) -> list[tuple]:
        """Every word of the set that meets this one, the closest first, each as `(closeness, word)`."""
        if word not in self.met:
            (script, key), projected = word
            near = [*self.starts.get((script, key[:self.keys.minimum]), ()),
                    *(self.starts.get(("projected", projected[:self.keys.minimum]), ()) if projected else ())]
            scored = [(close, other) for other in dict.fromkeys(near) if (close := self.keys.closeness(word, other))]
            self.met[word] = sorted(scored, key=lambda pair: pair[0], reverse=True)
        return self.met[word]

    def best(self, word: tuple) -> list[tuple]:
        """The words that meet this one most closely: an equal key before any prefix match, then the longest common start."""
        found = self.all(word)
        return [other for close, other in found if close == found[0][0] or close[0] == 2]

    def holds(self, word: tuple) -> bool:
        return word[0] in self.exact or bool(self.all(word))


class Text(Words):
    """The words of one text, in order too."""

    def __init__(self, keys: Keys, text: str) -> None:
        self.order = keys.words(text)
        super().__init__(keys, self.order)
        self.places: dict[tuple, list[int]] | None = None

    def names(self, name: tuple[tuple, ...]) -> bool:
        """Whether the text holds the name: its words side by side, in any order and in any form."""
        if not name or not all(map(self.holds, name)):
            return False
        if len(name) == 1:
            return True
        if self.places is None:
            self.places = {}
            for place, word in enumerate(self.order):
                self.places.setdefault(word, []).append(place)
        spots = min(([place for _close, other in self.all(word) for place in self.places[other]] for word in name), key=len)
        return any(self._beside(start, name) for start in {place - back for place in spots for back in range(len(name))} if start >= 0)

    def _beside(self, start: int, name: tuple[tuple, ...]) -> bool:
        window = self.order[start:start + len(name)]
        if len(window) < len(name):
            return False
        for word in name:
            close = max((pair for pair in ((self.keys.closeness(word, other), place) for place, other in enumerate(window)) if pair[0]), default=None)
            if close is None:
                return False
            del window[close[1]]
        return True
