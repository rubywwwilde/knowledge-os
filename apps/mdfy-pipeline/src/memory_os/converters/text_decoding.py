"""Decode the bytes of a text or CSV file: UTF-8, UTF-16 with a mark, or one of two Windows code pages.

One function, `decode_text`, serves the text converter and the CSV converter (SPEC-023). It looks at no binary
signature, no emptiness and no control character: each route keeps its own. It never touches the network and
holds no dependency. The choice between Windows-1251 and Windows-1252 is a pure function of the bytes.
"""

import os
import re
import unicodedata
from collections import Counter
from collections.abc import Mapping
from typing import NamedTuple

SETTING = "MEMORY_OS_LEGACY_TEXT_ENCODING"
ALIAS = "MEMORY_OS_CSV_LEGACY_ENCODING"
_MODES = ("auto", "windows-1251", "windows-1252", "none")
_ALIAS_MODES = ("windows-1251", "none")
_CODECS = {"windows-1251": "cp1251", "windows-1252": "cp1252"}

# `[^\W\d_]`: a letter; digits and the underscore break words.
_WORD = re.compile(r"[^\W\d_]+")
_SOUTH_SLAVIC = re.compile("[ЂЃЌЋЏђѓќћџЉЊљњЈјЅѕ]")
_UKRAINIAN_ONLY = re.compile("[єїґЄЇҐ]")
_NOT_UKRAINIAN = re.compile("[ыэъёЫЭЪЁ]")
NOT_TEXT = "not_text"
UNSUPPORTED = "unsupported"
_SPARED = frozenset("іІ")  # Ukrainian and Belarusian words of one letter


class Weighing(NamedTuple):
    words_1251: int | None
    odd_1251: int | None  # None when that reading does not decode
    words_1252: int | None
    odd_1252: int | None
    veto_1251: str  # none | south_slavic | ukrainian_mix


class Decoded(NamedTuple):
    text: str  # the decoded text, byte-order mark removed, line ends as in the source
    encoding: str  # utf-8 | utf-8-bom | utf-16-le | utf-16-be | windows-1251 | windows-1252
    basis: str  # valid_utf8 | byte_order_mark | identical | letters | guessed | setting
    weighed: Weighing | None  # the counts when the Windows rule weighed the two readings


class DecodeRefusal(ValueError):
    """args[0] is the kind, `NOT_TEXT` or `UNSUPPORTED`; `check` says why."""

    def __init__(self, kind: str, check: str, weighed: Weighing | None = None):
        super().__init__(kind)
        self.check = check
        self.weighed = weighed


class SettingInvalid(ValueError):
    """The legacy-encoding setting holds a value this module does not know, or the two names disagree."""


def legacy_mode(environ: Mapping[str, str] | None = None) -> str:
    """The mode of the fallback rows: `auto`, `windows-1251`, `windows-1252` or `none`.

    The CSV name is an alias with its SPEC-019 meanings only; when both names are set they must agree."""
    env = os.environ if environ is None else environ
    new, old = env.get(SETTING), env.get(ALIAS)
    if old is not None and old not in _ALIAS_MODES:
        raise SettingInvalid()
    if new is not None:
        if new not in _MODES or (old is not None and old != new):
            raise SettingInvalid()
        return new
    return "auto" if old is None else old


def _latin_letters() -> frozenset[str]:
    """Every Latin letter, ASCII or not, below U+3000 (a Western single-byte reading never goes past U+02FF)."""
    return frozenset(char for char in map(chr, range(0x41, 0x3000)) if char.isalpha()
                     and (char.isascii() or unicodedata.name(char, "").startswith("LATIN")))


_LATIN = _latin_letters()
_SINGLE = re.compile(r"(?<![^\W\d_])[^\x00-\x7f\W\d_](?![^\W\d_])")  # a word of one non-ASCII letter
_BREAK = re.compile(r"[\W\d_]")
_CHUNK = 1 << 22
_JUDGED = 100_000  # words whose verdict is kept between chunks


def _odd(word: str) -> bool:
    """Whether a marked word of two or more letters looks wrong in the reading it came from (clauses (a), (b), (d))."""
    if any("\u0400" <= char <= "\u04ff" and char.isalpha() for char in word) and any(c in _LATIN for c in word):
        return True  # (a)
    if all(ord(char) >= 0x80 and char in _LATIN for char in word):
        return True  # (b)
    if len(word) >= 4:  # (d): a capital after a small letter, as in the 1251 reading of KOI8-R or CP866 words
        lower = False
        for char in word:
            if char.islower():
                lower = True
            elif lower and char.isupper():
                return True
    return False


def _weigh(text: str, other: str | None) -> tuple[int, int]:
    """(marked words, odd words) of one reading; `other` is the same bytes read the other way, when they decode.

    The text is counted in chunks cut where no word runs over, and each chunk's words are judged once however often
    they repeat, so memory stays bounded; only a word of one letter needs its position (clause (c))."""
    marked = odd = 0
    singles = False
    judged: dict[str, bool] = {}
    start, length = 0, len(text)
    while start < length:
        end = min(start + _CHUNK, length)
        if end < length:
            found = _BREAK.search(text, end)
            end = found.start() if found else length
        for word, number in Counter(_WORD.findall(text, start, end)).items():
            if word.isascii():
                continue
            marked += number
            if len(word) == 1:
                singles = True
                continue
            verdict = judged.get(word)
            if verdict is None:
                verdict = _odd(word)
                if len(judged) < _JUDGED:
                    judged[word] = verdict
            if verdict:
                odd += number
        start = end
    if singles and other is not None:
        for found in _SINGLE.finditer(text):
            if found.group() not in _SPARED and not other[found.start()].isalpha():
                odd += 1
    return marked, odd


def _veto(text: str) -> str:
    if _SOUTH_SLAVIC.search(text):
        return "south_slavic"
    if _UKRAINIAN_ONLY.search(text) and _NOT_UKRAINIAN.search(text):
        return "ukrainian_mix"
    return "none"


def _try(data: bytes, codec: str) -> str | None:
    try:
        return data.decode(codec)
    except UnicodeDecodeError:
        return None


def _windows_auto(data: bytes) -> Decoded:
    r1251, r1252 = _try(data, "cp1251"), _try(data, "cp1252")
    if r1251 is None and r1252 is None:
        raise DecodeRefusal(UNSUPPORTED, "encoding_unknown")  # not expected: no byte is undefined in both
    if r1251 == r1252:
        return Decoded(r1251, "windows-1251", "identical", None)
    counts = {}
    for name, text, other in (("1251", r1251, r1252), ("1252", r1252, r1251)):
        counts[name] = _weigh(text, other) if text is not None else (None, None)
    veto = _veto(r1251) if r1251 is not None else "none"
    weighed = Weighing(*counts["1251"], *counts["1252"], veto)

    def plausible(reading: str | None, words: int | None, odd: int | None, other: str | None, vetoed: bool) -> bool:
        return (reading is not None and not vetoed and 20 * odd <= words
                and (words >= 1 or other is not None))

    first = plausible(r1251, weighed.words_1251, weighed.odd_1251, r1252, veto != "none")
    second = plausible(r1252, weighed.words_1252, weighed.odd_1252, r1251, False)
    if first and second:
        return Decoded(r1251, "windows-1251", "guessed", weighed)
    if first:
        return Decoded(r1251, "windows-1251", "letters", weighed)
    if second:
        return Decoded(r1252, "windows-1252", "letters", weighed)
    raise DecodeRefusal(UNSUPPORTED, "encoding_unknown", weighed)


def _check_round_trip(data: bytes, decoded: Decoded) -> Decoded:
    mark = {"utf-8-bom": b"\xef\xbb\xbf", "utf-16-le": b"\xff\xfe", "utf-16-be": b"\xfe\xff"}.get(decoded.encoding, b"")
    codec = _CODECS.get(decoded.encoding, decoded.encoding.removesuffix("-bom"))
    if mark + decoded.text.encode(codec) != data:
        raise DecodeRefusal(UNSUPPORTED, "round_trip", decoded.weighed)
    return decoded


def decode_text(data: bytes, environ: Mapping[str, str] | None = None) -> Decoded:
    """Decode strictly, by the nine rows of SPEC-023's table; the setting is read only at the fallback rows."""
    if data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        raise DecodeRefusal(UNSUPPORTED, "utf32")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16-le" if data.startswith(b"\xff\xfe") else "utf-16-be"
        try:
            text = data[2:].decode(encoding)
        except UnicodeDecodeError:
            raise DecodeRefusal(UNSUPPORTED, "bom_invalid") from None
        return _check_round_trip(data, Decoded(text, encoding, "byte_order_mark", None))
    if b"\x00" in data:
        raise DecodeRefusal(NOT_TEXT, "nul")
    if data.startswith(b"\xef\xbb\xbf"):
        try:
            text = data[3:].decode("utf-8")
        except UnicodeDecodeError:
            raise DecodeRefusal(UNSUPPORTED, "bom_invalid") from None
        return _check_round_trip(data, Decoded(text, "utf-8-bom", "byte_order_mark", None))
    text = _try(data, "utf-8")
    if text is not None:
        return _check_round_trip(data, Decoded(text, "utf-8", "valid_utf8", None))
    mode = legacy_mode(environ)  # raises SettingInvalid
    if mode == "none":
        raise DecodeRefusal(UNSUPPORTED, "legacy_off")
    if mode == "auto":
        return _check_round_trip(data, _windows_auto(data))
    text = _try(data, _CODECS[mode])
    if text is None:
        raise DecodeRefusal(UNSUPPORTED, "undefined_byte")
    return _check_round_trip(data, Decoded(text, mode, "setting", None))


def weighing_facts(weighed: Weighing, decoded: Decoded | None = None) -> dict:
    """The facts of the `ENCODING_WEIGHED` event: counts only, `-` for a reading that does not decode."""
    def count(value: int | None):
        return "-" if value is None else value

    facts = {"words_1251": count(weighed.words_1251), "odd_1251": count(weighed.odd_1251),
             "words_1252": count(weighed.words_1252), "odd_1252": count(weighed.odd_1252),
             "veto_1251": weighed.veto_1251}
    if decoded is not None:
        facts.update(encoding=decoded.encoding, basis=decoded.basis)
    return facts
