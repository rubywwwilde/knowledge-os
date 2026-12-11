"""Validate optional evidence in native sections against local source bytes."""

import re
import unicodedata
from collections import defaultdict


CREDIT_ROLES = {"title", "author", "date"}
_SPACE = re.compile(r"\s+")
_LABELS = {
    "title": r"(?:title|titre|título|titel|название|заглавие|題名|表題|タイトル|標題|标题|书名|書名|제목|عنوان)",
    "author": (
        r"(?:authors?|written by|by|auteurs?|autores?|autor(?:en)?|verfasser(?:in)?|авторы?|"
        r"написал[аи]?|著者|作者|撰者|저자|작성자|المؤلف|مؤلف)"
    ),
    "date": (
        r"(?:date|dated|published|publication date|fecha|data|datum|дата|опубликовано|"
        r"日付|刊行日|出版日|日期|发布日期|發佈日期|날짜|발행일|التاريخ|تاريخ)"
    ),
}
_DOCUMENT = r"(?:this document|document|this publication|publication|данного документа|документа)"


def _flat(value):
    return _SPACE.sub(" ", value).strip()


def text_fault(value, max_length, *, quote=False):
    """The rule code a string breaks (`type`, `blank`, `length`, `control`), or None."""
    if type(value) is not str:
        return "type"
    if not value or not value.strip():
        return "blank"
    if len(value) > max_length:
        return "length"
    # A quote copies the source's own text, which may hold a line or paragraph separator.
    if not all(unicodedata.category(char) not in {"Cc", "Cs", "Zl", "Zp"}
               or (quote and (char in "\r\n\t" or unicodedata.category(char) in {"Zl", "Zp"}))
               for char in value):
        return "control"
    return None


def _text(value, max_length, *, quote=False):
    return text_fault(value, max_length, quote=quote) is None






def _author_in_byline(value, byline):
    if value == byline:
        return True
    names = re.split(r"\s*(?:[,;&、，；＆]|\band\b|\by\b|\bet\b|\bи\b)\s*", byline)
    return value in names


def _labeled_credit(line, opening):
    for role, label in _LABELS.items():
        explicit = re.match(fr"{_DOCUMENT}\s+{label}\s*[:：–—]\s*", line, re.IGNORECASE)
        labeled = explicit
        if opening and not labeled:
            labeled = re.match(fr"{label}\s*[:：–—]\s*", line, re.IGNORECASE)
            if role == "author" and not labeled:
                labeled = re.match(r"(?:by|written by|por|par|автор)\s+", line, re.IGNORECASE)
        if labeled:
            return role, line[labeled.end():]
    return None


def credit_role_supported(role, value, quote, *, opening, first_line=False, allow_layout_fallback=True):
    """Check for a document credit cue instead of accepting arbitrary prose."""
    line = _flat(quote).strip("#* ")
    value = _flat(value)
    labeled = _labeled_credit(line, opening)
    if labeled:
        labeled_role, tail = labeled
        return role == labeled_role and (
            _author_in_byline(value, tail) if role == "author" else tail == value
        )

    if not opening or not allow_layout_fallback:
        return False
    if role == "title":
        return first_line and line == value
    if ":" in line or "：" in line or re.search(r"\s[–—]\s", line):
        return False
    if first_line or len(line) > 120 or len(line.split()) > 8 or line.endswith(("!", "?", "。", "！", "？")):
        return False
    if role == "author":
        return _author_in_byline(value, line)
    return line == value


















def document_credits(toc: dict) -> dict:
    """Collect distinct document credits, withhold conflicting singleton values."""
    roles = defaultdict(dict)
    for section_id, entry in toc.items():
        for credit in entry.get("credits", ()):
            role, value = credit["role"], credit["value"]
            key = unicodedata.normalize("NFC", _flat(value)).casefold()
            roles[role].setdefault(key, {
                "value": value, "section_id": section_id, "evidence": credit["evidence"],
            })
    result = {}
    for role in ("title", "date"):
        if len(roles[role]) == 1:
            result[role] = next(iter(roles[role].values()))
    if roles["author"]:
        result["authors"] = list(roles["author"].values())
    return result


