"""Words, stems and literal terms of a question and of the indexed text.

Ported from the earlier engine (`search.py` at its tag `last-with-graph-and-search`): the folding, the Russian and English
Snowball stems, the choice of the question's literal terms and the rule that finds a term as a whole string.
"""

from __future__ import annotations

import re
import unicodedata

import snowballstemmer

ENGINE_DEPTH = 50
EQUAL_PLACES = 9
COMMON_SHARE = 0.05
COMMON_FLOOR = 5
MAX_TERMS = 32
MAX_STEMS = 64
TOKEN = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+")
QUOTED = re.compile(r"«([^»]+)»|\"([^\"]+)\"|“([^”]+)”")
TERM_BREAK = re.compile(r"[\s«»\"“”();!?]+|,(?!\d)|(?<!\d),")
LATIN_RUN = re.compile(r"[A-Za-z][A-Za-z0-9&+.-]*(?:[ \t]+[A-Za-z][A-Za-z0-9&+.-]*)*")
NAME_RUN = re.compile(r"[А-ЯЁ][а-яё]+(?:[ \t]+[А-ЯЁ][а-яё]+)*")
THOUSANDS = re.compile(r"(?<=\d)[   ](?=\d{3}(?!\d))")
EDGE = "0-9a-zа-я"
LETTER = re.compile(r"[^\W\d_]")

STOP_WORDS = frozenset("""
и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по ее мне было вот от меня еще нет о из ему
теперь когда даже ну ли если уже или ни быть был него до вас нибудь уж вам ведь там потом себя ей может они тут где есть
надо ней для мы тебя их чем была сам чтоб без будто чего раз тоже себе под будет ж тогда кто этот того потому этого какой
какая какие какое каком какую каких ним здесь этом мой моя мое мои моих моей моего тем чтобы нее были куда зачем всех при
об после над тот через эти нас про них эту этой перед том такой им между это эта
the a an of to in on and or is are was were what which who how my me i do does did for with at by from it this that
""".split())

RUSSIAN = snowballstemmer.stemmer("russian")
ENGLISH = snowballstemmer.stemmer("english")


def fold(text: str) -> str:
    """One Unicode form, no case, е for ё, single spaces, no thousands separators inside numbers."""
    plain = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    return THOUSANDS.sub("", " ".join(plain.split()))


def stem(token: str) -> str:
    if token[:1].isdigit():
        return token
    if re.fullmatch(r"[a-z]+", token):
        return ENGLISH.stemWord(token)
    if re.fullmatch(r"[а-я]+", token):
        return RUSSIAN.stemWord(token)
    return token


def stems_of(text: str) -> list[str]:
    return [stem(token) for token in TOKEN.findall(fold(text))]


def query_stems(query: str) -> list[str]:
    """The distinct stems of a question; words without meaning are left out unless nothing else is left."""
    tokens = TOKEN.findall(fold(query))
    kept = [token for token in tokens if token not in STOP_WORDS] or tokens
    return list(dict.fromkeys(stem(token) for token in kept))[:MAX_STEMS]


def normalize_term(value: str) -> str:
    """A header list value as the filters compare it: NFC, casefolded, whitespace collapsed."""
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def exact_terms(query: str) -> dict[str, float]:
    """The literal terms of a question, folded, with their weights: quoted phrases and runs of several names weigh 2, single
    names and anything with a digit weigh 1. The first word of a sentence is not taken for a name, and a bare number of one
    or two digits is not taken at all."""
    terms: dict[str, float] = {}
    for match in QUOTED.finditer(query):
        phrase = fold(next(group for group in match.groups() if group))
        if phrase:
            terms[phrase] = 2.0
    for token in TERM_BREAK.split(fold(query)):
        term = token.strip(".,:%-")
        if any(char.isdigit() for char in term) and not re.fullmatch(r"\d{1,2}", term):
            terms.setdefault(term, 1.0)
    for match in LATIN_RUN.finditer(query):
        run = fold(match.group()).strip(".-")
        words = [word.strip(".-") for word in run.split()]
        if len(words) > 1:
            terms.setdefault(run, 2.0)
        for word in words:
            if len(word) >= 2:
                terms.setdefault(word, 1.0)
    for match in NAME_RUN.finditer(query):
        words = match.group().split()
        opens_sentence = not query[:match.start()].strip() or query[:match.start()].rstrip()[-1:] in ".?!…"
        if opens_sentence or fold(words[0]) in STOP_WORDS:
            words = words[1:]
        while words and fold(words[-1]) in STOP_WORDS:
            words = words[:-1]
        if words:
            terms.setdefault(fold(" ".join(words)), 2.0 if len(words) > 1 else 1.0)
    return dict(list(terms.items())[:MAX_TERMS])


def term_pattern(term: str) -> re.Pattern:
    """A term as a whole string: a term with a letter must not touch a letter or a digit; a term of digits and signs must not be
    part of a longer number but may touch a letter."""
    if LETTER.search(term):
        return re.compile(f"(?<![{EDGE}]){re.escape(term)}(?![{EDGE}])")
    return re.compile(f"(?<![0-9])(?<![0-9][.,]){re.escape(term)}(?![0-9]|[.,][0-9])")


def is_flat(ranking: list[tuple[int, float]]) -> bool:
    return len({round(score, EQUAL_PLACES) for _, score in ranking}) <= 1


def levels(ranking: list[tuple[int, float]]) -> dict[int, float]:
    """Min-max over one engine's list, 0..1; in a flat list of g documents each gets 1 - (g - 1) / (2 * ENGINE_DEPTH)."""
    if not ranking:
        return {}
    values = [score for _, score in ranking]
    low, high = min(values), max(values)
    if is_flat(ranking):
        flat = 1 - (len(ranking) - 1) / (2 * ENGINE_DEPTH)
        return {doc: flat for doc, _ in ranking}
    return {doc: (score - low) / (high - low) for doc, score in ranking}
