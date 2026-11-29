"""Validate optional evidence in native sections against local source bytes."""

import re
import unicodedata
from collections import defaultdict

from .section_windows import SectionSource

CREDIT_FIELDS = {"role", "value", "quote"}
CLAIM_FIELDS = {"subject", "relation", "object", "attribution", "quote"}
CREDIT_ROLES = {"title", "author", "date"}
_LINE_WRAP = r"(?:[^\S\r\n]*\r?\n[^\S\r\n]*|[^\S\r\n]+)"
_SPACE = re.compile(r"\s+")
_REFERENCE = re.compile(
    r"(?im)^[ \t#]*(?:references|bibliography|works cited|bibliografia|литература|"
    r"список литературы|источники)[ \t:]*$"
)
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


def _find_quote(quote, runs, *, scan_pages=()):
    # A line wrap may replace existing whitespace. It cannot insert whitespace
    # into a word or turn a paragraph boundary into a continuous quote.
    if not _text(quote, 800, quote=True) or re.search(r"\n[^\S\r\n]*\r?\n", quote):
        return None
    words = _flat(quote).split(" ")
    pattern = re.compile(r"(?=(" + _LINE_WRAP.join(map(re.escape, words)) + r"))")
    found = None
    for base, body_byte, page, text in runs:
        for match in pattern.finditer(text):
            left, right = match.span(1)
            if ((words[0][0].isalnum() and left and text[left - 1].isalnum())
                    or (words[-1][-1].isalnum() and right < len(text) and text[right].isalnum())):
                continue
            if found is not None or page in scan_pages:
                return None
            original = match[1]
            start = body_byte + len(text[:left].encode("utf-8"))
            found = (base + left, {
                "quote": original, "start_byte": start, "end_byte": start + len(original.encode("utf-8")),
                **({"page": page} if page is not None else {}), "source": "native",
            })
    return found


def _credit_value(value, quote):
    words = map(re.escape, _flat(value).split())
    pattern = r"(?<!\w)" + _LINE_WRAP.join(words) + r"(?!\w)"
    matches = list(re.finditer(pattern, quote))
    return matches[0].group() if len(matches) == 1 else None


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


def _text_title_cue(line, following):
    if re.match(r"[ \t]{0,3}#{1,6}[ \t]+", line):
        return True
    if re.match(r"[ \t]{0,3}(?:=+|-+)[ \t]*(?:\n|$)", following):
        return True

    # A plain-text title can be printed immediately above a credited byline
    # and date. Keep an isolated opening sentence out of the document credits.
    opening_lines = following[:1_200].split("\n")
    next_lines = [value.strip() for value in opening_lines if value.strip()][:2]
    cues = [_labeled_credit(value, opening=True) for value in next_lines]
    return (len(line) <= 160 and not line.rstrip().endswith((".", "!", "?", "。", "！", "？"))
            and {cue[0] for cue in cues if cue and cue[1]} == {"author", "date"})


def native_opening_credits(text):
    """Recognize an adjacent title/byline/date block at the head of native Markdown."""
    lines = [line.strip() for line in text[:1200].splitlines() if line.strip()][:3]
    if len(lines) != 3 or not re.fullmatch(r"#{1,6} +.+", lines[0]):
        return []
    title, byline, date = lines
    author = re.fullmatch(r"(?:(?:an?|the|une?|un[ae]?) +[^\W\d_]+ +)?(?:by|par|por) +(.{1,120})",
                          byline, re.IGNORECASE)
    # Require a standalone calendar date as corroboration, not an adjacent narrative sentence.
    if not author or not re.fullmatch(
        r"(?:[0-9]{4}[-/.][0-9]{1,2}[-/.][0-9]{1,2}|[0-9]{1,2} +[^\W\d_]+ +[0-9]{4}|"
        r"[^\W\d_]+ +[0-9]{1,2},? +[0-9]{4})", date
    ):
        return []
    name = author[1].strip()
    if len(name.split()) > 8 or any(c in name for c in ".!?;:[]()<>"):
        return []
    return [{"role": "author", "value": name, "quote": byline},
            {"role": "date", "value": date, "quote": date}]


def _credit(source, role, value, position, evidence, references):
    value = _credit_value(value, evidence["quote"])
    if value is None:
        return None
    if references is not None and references <= position:
        return None
    # Begin at the first eligible document lines. PDF credits also stay on
    # the first page with native text.
    opening = evidence.get("page") == source.slices[0].page and position <= 1_200
    first_line = False
    if opening:
        beginning = source.stream[:position]
        first_line = not beginning.strip("#* \t\r\n")
        opening = sum(bool(line.strip()) for line in beginning.splitlines()) <= 6
    line_start = source.stream.rfind("\n", 0, position) + 1
    quote_end = position + len(evidence["quote"])
    line_end = source.stream.find("\n", quote_end)
    if line_end < 0:
        line_end = len(source.stream)
    prefix = source.stream[line_start:position]
    suffix = source.stream[quote_end:line_end]
    # Require enough surrounding text to identify the role, and reject a
    # guessed title, author or date quoted out of a larger prose line.
    if prefix.strip("#* \t") or suffix.strip("#* \t"):
        return None
    allow_layout = source.paginated or (
        role == "title" and first_line
        and _text_title_cue(prefix + evidence["quote"] + suffix, source.stream[line_end + 1:line_end + 1_201])
    )
    if opening and not source.paginated and any(
        row == {"role": role, "value": value, "quote": evidence["quote"]}
        for row in native_opening_credits(source.stream)
    ):
        return {"role": role, "value": value, "evidence": evidence}
    if not credit_role_supported(role, value, evidence["quote"], opening=opening, first_line=first_line,
                                 allow_layout_fallback=allow_layout):
        return None
    return {"role": role, "value": value, "evidence": evidence}


def _rows_fault(rows, field, limit, fields, roles=None):
    """(field, rule) of the first broken credit or claim row, or None."""
    if type(rows) is not list:
        return field, "type"
    if len(rows) > limit:
        return field, "count"
    for row in rows:
        if type(row) is not dict:
            return field, "type"
        if row.keys() != fields:
            return field, "keys"
        if roles is not None:
            if type(row["role"]) is not str:
                return field, "type"
            if row["role"] not in roles:
                return field, "enum"
        for key, size in (("value", 240), ("quote", 800)) if roles is not None else (
                ("subject", 160), ("relation", 160), ("object", 400), ("attribution", 240), ("quote", 800)):
            if (rule := text_fault(row[key], size, quote=roles is not None or key == "quote")):
                return field, rule
    return None


def evidence_fault(credits, claims):
    """(field, rule) of the first rule the credit and claim rows break, or None."""
    return (_rows_fault(credits, "credits", 12, CREDIT_FIELDS, CREDIT_ROLES)
            or _rows_fault(claims, "claims", 12, CLAIM_FIELDS))


def valid_evidence_shape(credits, claims):
    return evidence_fault(credits, claims) is None


def reference_heading(text):
    match = _REFERENCE.search(text)
    return match.start() if match else None


def validate_evidence(source: SectionSource, start, end, credits, claims, rejected, references, *,
                      native_source: SectionSource | None = None, scan_pages=()):
    if not credits and not claims:
        return [], []
    runs = tuple(source.evidence_runs(start, end))
    grounded_credits = []
    grounded_claims = []
    for row in credits:
        match = _find_quote(row["quote"], runs, scan_pages=scan_pages)
        if match is None:
            rejected("credit_quote")
            continue
        position, evidence = match
        if native_source is not None:
            position = native_source.position_at_byte(evidence["start_byte"])
        credit = _credit(native_source or source, row["role"], row["value"], position, evidence, references)
        if credit is None:
            rejected("credit_role_or_value")
        elif credit not in grounded_credits:
            grounded_credits.append(credit)
    for row in claims:
        match = _find_quote(row["quote"], runs, scan_pages=scan_pages)
        if match is None:
            rejected("claim_quote")
            continue
        claim = {key: row[key] for key in ("subject", "relation", "object", "attribution")}
        claim["evidence"] = match[1]
        if claim not in grounded_claims:
            grounded_claims.append(claim)
    return grounded_credits, grounded_claims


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


def withheld_roles(toc: dict) -> set:
    """The singleton credit roles (title, date) for which two distinct values were found and so none is kept."""
    keys = defaultdict(set)
    for entry in toc.values():
        for credit in entry.get("credits", ()):
            keys[credit["role"]].add(unicodedata.normalize("NFC", _flat(credit["value"])).casefold())
    return {role for role in ("title", "date") if len(keys[role]) > 1}
