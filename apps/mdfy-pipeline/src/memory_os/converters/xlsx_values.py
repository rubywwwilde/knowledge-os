"""Cell values of an XLSX worksheet: canonical numbers, number formats, dates and string clean-up.

Everything here is a pure function of the text it is given. Numbers are read as exact decimals; nothing uses a
float, a clock or a locale.
"""

import re
from datetime import date
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Context, Decimal, InvalidOperation

from .sheet_render import MAX_TEXT

PRECISE = Context(prec=2 * MAX_TEXT + 64, rounding=ROUND_HALF_UP, Emin=-999_999_999, Emax=999_999_999)
ROUND15 = Context(prec=15, rounding=ROUND_HALF_UP, Emin=-999_999_999, Emax=999_999_999)
MAX_DOUBLE = Decimal("1.7976931348623157E308")
LOW, HIGH = Decimal("1E-9"), Decimal("1E15")
_NUMBER = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?", re.ASCII)

_ESCAPE = re.compile(r"_x([0-9A-Fa-f]{4})_")
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x80-\x9f\ud800-\udfff]")
_DIRTY = re.compile("_x[0-9A-Fa-f]{4}_|[\x00-\x08\x0b\x0c\x0e-\x1f\x80-\x9f\ud800-\udfff]")


def is_dirty(text: str) -> bool:
    return _DIRTY.search(text) is not None


def clean_string(text: str) -> tuple[str, int]:
    """Decode `_xHHHH_` escapes, then remove control characters and lone surrogates; return (text, removed)."""
    text = _ESCAPE.sub(lambda found: chr(int(found.group(1), 16)), text)
    cleaned, removed = _CONTROL.subn("", text)
    return cleaned, removed


def parse_number(text: str) -> Decimal | None:
    """The exact decimal of a `v` that fits xsd:double's lexical form and the IEEE range, else None."""
    if not _NUMBER.fullmatch(text):
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if abs(value) <= MAX_DOUBLE else None


def canonical(value: Decimal) -> str:
    """Round to 15 significant digits, half away from zero; plain notation for 1E-9 up to 1E15, else `ME±N`."""
    if value == 0:
        return "0"
    rounded = ROUND15.plus(value)
    sign = "-" if rounded < 0 else ""
    magnitude = abs(rounded)
    if LOW <= magnitude < HIGH:
        text = format(magnitude, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return sign + text
    normal = magnitude.normalize()
    digits = normal.as_tuple().digits
    exponent = normal.adjusted()
    mantissa = str(digits[0]) + ("." + "".join(map(str, digits[1:])) if len(digits) > 1 else "")
    return f"{sign}{mantissa}E{'+' if exponent >= 0 else '-'}{abs(exponent)}"


def times_hundred(value: Decimal) -> Decimal:
    parts = value.as_tuple()
    return Decimal((parts.sign, parts.digits, parts.exponent + 2))


# -- number formats ------------------------------------------------------------------------
#
# A code is split into sections; a date or time code is told from a number code by its first section, as before.
# A number is shown as Excel displays it (SPEC-019, Q-027), with `.` as the decimal point and U+202F as the grouping.

U202F = "\u202f"
MAX_CODE = 255  # characters of a format code, as read from `formatCode`
MAX_PLACEHOLDERS = 32  # digit placeholders in one section
MAX_PERCENTS = 4  # `%` signs in one section
DATE_IDS = {14, 15, 16, 17, 27, 28, 29, 30, 31, 36, 50, 51, 54, 57, 58}
AMBIGUOUS_IDS = {34, 35, 52, 53, 55, 56}  # East Asian ids whose class depends on the locale: not guessed
FRACTION_IDS = {12, 13}
BUILTIN_CODES = {
    1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 5: "#,##0_);(#,##0)", 6: "#,##0_);[Red](#,##0)",
    7: "#,##0.00_);(#,##0.00)", 8: "#,##0.00_);[Red](#,##0.00)", 9: "0%", 10: "0.00%", 11: "0.00E+00",
    18: "h:mm AM/PM", 19: "h:mm:ss AM/PM", 20: "h:mm", 21: "h:mm:ss", 22: "yyyy-mm-dd h:mm",
    32: "hh:mm", 33: "hh:mm:ss", 37: "#,##0 ;(#,##0)", 38: "#,##0 ;[Red](#,##0)", 39: "#,##0.00;(#,##0.00)",
    40: "#,##0.00;[Red](#,##0.00)", 41: '_(* #,##0_);_(* (#,##0);_(* "-"_);_(@_)',
    42: '_(* #,##0_);_(* (#,##0);_(* "-"_);_(@_)', 43: '_(* #,##0.00_);_(* (#,##0.00);_(* "-"??_);_(@_)',
    44: '_(* #,##0.00_);_(* (#,##0.00);_(* "-"??_);_(@_)', 45: "mm:ss", 46: "[h]:mm:ss", 47: "mm:ss.0",
    48: "##0.0E+0", 49: "@",
}
for _number in DATE_IDS:
    BUILTIN_CODES[_number] = "yyyy-mm-dd"
BUILTIN_CODES.update({12: "# ?/?", 13: "# ??/??"})
_ELAPSED = re.compile(r"(?i)(h{1,2}|m{1,2}|s{1,2})")
_TOKENS = re.compile(r"am/pm|a/p|y+|m+|d+|h+|s+|[\x01\x02\x03]", re.IGNORECASE)
_FRACTION_DIGITS = re.compile(r"(?:s+|\x03)\.(0+)", re.IGNORECASE)


class Section:
    __slots__ = ("tokens", "condition", "empty", "digits", "percents")

    def __init__(self, text: str):
        self.empty = text == ""
        self.condition = False
        self.tokens = []
        index, length = 0, len(text)
        tokens = self.tokens
        while index < length:
            char = text[index]
            if char == '"':
                end = text.find('"', index + 1)
                end = length if end < 0 else end
                tokens.append(("lit", text[index + 1:end]))
                index = end + 1
            elif char == "\\":
                tokens.append(("lit", text[index + 1:index + 2]))
                index += 2
            elif char == "_":
                tokens.append(("lit", " "))
                index += 2
            elif char == "*":
                index += 2
            elif char == "[":
                end = text.find("]", index)
                end = length if end < 0 else end
                group = text[index + 1:end]
                if group.startswith("$"):
                    tokens.append(("lit", group[1:].split("-", 1)[0]))
                elif group[:1] in ("<", ">", "="):
                    self.condition = True
                index = end + 1
            elif char in "0#?":
                tokens.append(("d", char))
                index += 1
            elif char == ".":
                tokens.append(("point",))
                index += 1
            elif char == ",":
                tokens.append(("comma",))
                index += 1
            elif char == "%":
                tokens.append(("percent",))
                index += 1
            elif text[index:index + 7].lower() == "general":
                tokens.append(("general",))
                index += 7
            elif char in "Ee" and text[index + 1:index + 2] in ("+", "-"):
                end = index + 2
                while end < length and text[end] == "0":
                    end += 1
                tokens.append(("exp", text[index + 1], end - index - 2))
                index = end
            elif char == "@":
                tokens.append(("at",))
                index += 1
            else:
                tokens.append(("lit", char))
                index += 1
        self.digits = self.percents = 0  # what the caps of SPEC-019 ("Caps on a code") count
        for token in tokens:
            kind = token[0]
            if kind == "d":
                self.digits += 1
            elif kind == "exp":
                self.digits += token[2]
            elif kind == "percent":
                self.percents += 1

    def over_cap(self) -> bool:
        return self.digits > MAX_PLACEHOLDERS or self.percents > MAX_PERCENTS

    def fraction(self) -> bool:
        kinds = [token[0] == "lit" and token[1] == "/" for token in self.tokens]
        for position, found in enumerate(kinds):
            if found and any(t[0] == "d" for t in self.tokens[:position]) and \
                    any(t[0] == "d" or (t[0] == "lit" and t[1].isdigit()) for t in self.tokens[position + 1:]):
                return True
        return False


class Format:
    """A parsed code: a date or time with its units, or number sections."""

    __slots__ = ("kind", "sections", "ambiguous", "unsupported", "has_date", "hours", "minutes", "seconds",
                 "fraction_digits", "elapsed", "plain_general")

    def __init__(self, kind="number", sections=None, ambiguous=False, unsupported=False):
        self.kind = kind
        self.sections = sections or [Section("General")]
        self.ambiguous = ambiguous
        self.unsupported = unsupported
        self.plain_general = kind == "number" and (ambiguous or sections is None)
        self.has_date = self.hours = self.minutes = self.seconds = False
        self.fraction_digits = 0
        self.elapsed = None

    @property
    def cls(self):  # kept for callers that ask what kind of code this is
        return self.kind

    def text_section(self):
        """The section that serves text cells: the fourth, or the only one when it holds `@`."""
        if len(self.sections) == 4:
            return self.sections[3]
        if len(self.sections) == 1 and any(t[0] == "at" for t in self.sections[0].tokens):
            return self.sections[0]
        return None


GENERAL = Format()


def over_cap_format() -> Format:
    """The format of a code past a cap: every number is shown by the `General` rule and counted as unsupported."""
    return Format("number", [Section("General")], unsupported=True)


def _split_sections(code: str) -> list[str]:
    parts, current = [], []
    quote = bracket = False
    index = 0
    while index < len(code):
        char = code[index]
        if quote:
            current.append(char)
            quote = char != '"'
        elif char == "\\":
            current.append(code[index:index + 2])
            index += 1
        elif bracket:
            current.append(char)
            bracket = char != "]"
        elif char == '"':
            quote = True
            current.append(char)
        elif char == "[":
            bracket = True
            current.append(char)
        elif char == ";":
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
        index += 1
    parts.append("".join(current))
    return parts


def _scan(section: str) -> list[tuple[str, str]]:
    items = []
    index, length = 0, len(section)
    while index < length:
        char = section[index]
        if char == '"':
            end = section.find('"', index + 1)
            end = length if end < 0 else end
            items.append(("lit", section[index + 1:end]))
            index = end + 1
        elif char == "\\":
            items.append(("lit", section[index + 1:index + 2]))
            index += 2
        elif char in "_*":
            index += 2
        elif char == "[":
            end = section.find("]", index)
            end = length if end < 0 else end
            group = section[index + 1:end]
            if _ELAPSED.fullmatch(group):
                items.append(("el", group[0].lower()))
            elif group.startswith("$"):
                items.append(("lit", group[1:].split("-", 1)[0]))
            index = end + 1
        else:
            items.append(("ch", char))
            index += 1
    return items


def _date_format(first: str):
    """The units of a date or time code from its first section, or None when it is a number code."""
    items = _scan(first)
    marks = {"h": "\x01", "m": "\x02", "s": "\x03"}
    text = "".join(marks[value] if kind == "el" else value if kind == "ch" else "\x00" for kind, value in items)
    tokens = [found.group().lower() for found in _TOKENS.finditer(text)]
    names = []
    for token in tokens:
        if token in ("\x01", "\x02", "\x03"):
            names.append({"\x01": "h", "\x02": "m", "\x03": "s"}[token])
        elif token in ("am/pm", "a/p"):
            names.append("ampm")
        else:
            names.append(token[0])
    elapsed = next(({"\x01": "h", "\x02": "m", "\x03": "s"}[t] for t in tokens if t in ("\x01", "\x02", "\x03")), None)
    has_date = hours = minutes = seconds = False
    for position, token in enumerate(tokens):
        name = names[position]
        if token in ("\x01", "\x02", "\x03"):
            hours |= name == "h"
            minutes |= name == "m"
            seconds |= name == "s"
        elif name in ("y", "d"):
            has_date = True
        elif name == "h":
            hours = True
        elif name == "s":
            seconds = True
        elif name == "m":
            before = next((names[i] for i in range(position - 1, -1, -1) if names[i] in "ymdhs" and names[i]), None)
            after = next((names[i] for i in range(position + 1, len(names)) if names[i] in "ymdhs" and names[i]),
                         None)
            if before == "h" or after == "s":
                minutes = True
            else:
                has_date = True
    if not (elapsed or has_date or hours or minutes or seconds):
        return None
    fmt = Format("elapsed" if elapsed else "date")
    fmt.has_date, fmt.hours, fmt.minutes, fmt.seconds, fmt.elapsed = has_date and not elapsed, hours, minutes, \
        seconds, elapsed
    found = _FRACTION_DIGITS.search(text)
    fmt.fraction_digits = len(found.group(1)) if found else 0
    return fmt


def parse_format(code: str, cache: dict | None = None) -> Format:
    """The parsed code. A code past a cap is not parsed (SPEC-019, "Caps on a code"). With `cache`, a code is parsed
    once per conversion; nothing is kept between conversions."""
    if cache is not None:
        found = cache.get(code)
        if found is not None:
            return found
    if len(code) > MAX_CODE:
        found = over_cap_format()
    else:
        sections = _split_sections(code)
        found = _date_format(sections[0])
        if found is None:
            parsed = [Section(text) for text in sections[:4]]
            found = Format("number", parsed, unsupported=any(s.condition or s.fraction() or s.over_cap()
                                                              for s in parsed))
        elif found.fraction_digits > MAX_PLACEHOLDERS:
            found = over_cap_format()
    if cache is not None:
        cache[code] = found
    return found


def builtin_format(number: int, cache: dict | None = None) -> Format:
    if number in AMBIGUOUS_IDS:
        return Format("number", ambiguous=True)
    code = BUILTIN_CODES.get(number)
    return parse_format(code, cache) if code else GENERAL


# -- display of numbers --------------------------------------------------------------------


def round15(value: Decimal) -> Decimal:
    return ROUND15.plus(value) if value != 0 else Decimal(0)


def _quantize(value: Decimal, places: int) -> Decimal:
    return PRECISE.quantize(value, Decimal(1).scaleb(-places))


LOW4, HIGH11, HIGH15 = Decimal("1E-4"), Decimal("1E11"), Decimal("1E15")


def general_text(value: Decimal) -> str:
    """Excel's `General` in a column of standard width: at most 11 characters, scientific when plain does not fit;
    but a whole number of up to 15 digits keeps all of them (the owner's choice, Q-034)."""
    if value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    magnitude = abs(value)
    if magnitude < HIGH15 and magnitude == magnitude.to_integral_value():
        return sign + str(int(magnitude))
    budget = 11 - len(sign)
    if LOW4 <= magnitude < HIGH11:
        text = format(magnitude, "f")  # a value of at most 15 digits usually fits as written: no rounding needed
        if len(text) <= budget:
            if "." in text:
                text = text.rstrip("0").rstrip(".")
            return sign + text
        places = max(0, min(10, budget - max(magnitude.adjusted() + 1, 1) - 1))
        while True:
            text = format(_quantize(magnitude, places), "f")
            if len(text) <= budget:
                if "." in text:
                    text = text.rstrip("0").rstrip(".")
                return sign + text
            if places == 0:
                break
            places -= 1
    exponent = magnitude.adjusted()
    mantissa = PRECISE.scaleb(magnitude, -exponent)
    for places in range(10, -1, -1):
        rounded, shown = _quantize(mantissa, places), exponent
        if rounded >= 10:
            rounded, shown = PRECISE.scaleb(rounded, -1), shown + 1
        text = format(rounded, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        text = f"{sign}{text}E{'+' if shown >= 0 else '-'}{abs(shown):02d}"
        if len(text) <= 11:
            return text
    return text


def _plain(tokens, value: Decimal) -> str:
    """Lay a non-negative, already scaled value out over the digit placeholders of `tokens` (no exponent)."""
    point = next((i for i, t in enumerate(tokens) if t[0] == "point"), None)
    decimals = [i for i, t in enumerate(tokens) if t[0] == "d" and point is not None and i > point]
    integers = [i for i, t in enumerate(tokens) if t[0] == "d" and (point is None or i < point)]
    rounded = _quantize(value, len(decimals))
    whole, _, fraction = format(rounded, "f").partition(".")
    fraction = fraction.ljust(len(decimals), "0")
    digits = "" if whole == "0" else whole
    # the grouping comma sits between two integer placeholders; scaling commas are handled by the caller
    grouped = any(t[0] == "comma" and integers and integers[0] < i < integers[-1] for i, t in enumerate(tokens)
                  if point is None or i < point)
    # decimals: a trailing zero under `#` is dropped and under `?` becomes a space, back to the last `0`
    last_zero = max((n for n, i in enumerate(decimals) if tokens[i][1] == "0"), default=-1)
    shown = {}
    drop = True
    for n in range(len(decimals) - 1, last_zero, -1):
        char = fraction[n]
        if drop and char == "0":
            shown[decimals[n]] = "" if tokens[decimals[n]][1] == "#" else " "
        else:
            drop = False
            shown[decimals[n]] = char
    for n in range(0, last_zero + 1):
        shown[decimals[n]] = fraction[n]
    items = []
    placeholders = len(integers)
    position = 0
    for i, token in enumerate(tokens):
        kind = token[0]
        if kind == "d" and i in shown:
            items.append(("lit", shown[i]))
        elif kind == "d" and i in integers:
            slot = placeholders - 1 - position  # from the right
            position += 1
            if slot < len(digits):
                char = digits[-1 - slot]
                if slot == placeholders - 1 and len(digits) > placeholders:
                    char = digits[:len(digits) - placeholders + 1]
            else:
                char = {"0": "0", "?": " ", "#": ""}[token[1]]
            for single in char:
                items.append(("dig", single))
        elif kind == "lit":
            items.append(("lit", token[1]))
        elif kind == "point":
            if placeholders == 0 and digits:
                items.extend(("dig", single) for single in digits)
            items.append(("lit", "."))
        elif kind == "percent":
            items.append(("lit", "%"))
    if grouped:
        out, count = [], 0
        positions = [n for n, item in enumerate(items) if item[0] == "dig"]
        for n in range(len(items) - 1, -1, -1):
            out.append(items[n][1])
            if items[n][0] == "dig":
                count += 1
                if count % 3 == 0 and positions and n > positions[0]:
                    out.append(U202F)
        return "".join(reversed(out))
    return "".join(item[1] for item in items)


def _section_text(tokens, value: Decimal, signed: bool = False) -> str:
    """The display of a non-negative 15-digit value under one number section; `signed` when a `General` in it
    stands for a negative value (the only section), whose minus counts in its 11 characters."""
    if any(t[0] in ("general", "at") for t in tokens):
        return "".join(general_text(-value if signed else value) if t[0] in ("general", "at") else t[1] if t[0] == "lit" else ""
                       for t in tokens)
    percents = sum(1 for t in tokens if t[0] == "percent")
    value = PRECISE.scaleb(value, 2 * percents)
    exponent_at = next((i for i, t in enumerate(tokens) if t[0] == "exp"), None)
    body = tokens if exponent_at is None else tokens[:exponent_at]
    point = next((i for i, t in enumerate(body) if t[0] == "point"), None)
    digit_positions = [i for i, t in enumerate(body) if t[0] == "d"]
    scale = 0
    counted = set()
    if digit_positions:
        n = digit_positions[-1] + 1
        while n < len(body) and body[n][0] == "comma":
            counted.add(n)
            scale += 1
            n += 1
    if point is not None:
        n = point - 1
        while n >= 0 and body[n][0] == "comma":
            if n not in counted and any(i < n for i in digit_positions):
                counted.add(n)
                scale += 1
            n -= 1
    if scale:
        value = PRECISE.scaleb(value, -3 * scale)
    body = [t for i, t in enumerate(body) if i not in counted]  # scaling commas scale, they do not group
    if exponent_at is None:
        return _plain(body, value)
    point = next((i for i, t in enumerate(body) if t[0] == "point"), None)
    _, sign, zeros = tokens[exponent_at]
    integers = [t for i, t in enumerate(body) if t[0] == "d" and (point is None or i < point)]
    decimals = sum(1 for i, t in enumerate(body) if t[0] == "d" and point is not None and i > point)
    width = len(integers)
    engineering = width > 1 and integers[0][1] == "#"
    if value == 0:
        exponent, mantissa = 0, Decimal(0)
    else:
        adjusted = value.adjusted()
        exponent = (adjusted // width) * width if engineering else adjusted - (max(width, 1) - 1)
        mantissa = _quantize(PRECISE.scaleb(value, -exponent), decimals)
        if mantissa >= Decimal(10) ** max(width, 1):
            exponent += width if engineering else 1
            mantissa = _quantize(PRECISE.scaleb(value, -exponent), decimals)
    text = _plain(body, mantissa)
    mark = "-" if exponent < 0 else "+" if sign == "+" else ""
    tail = "".join(t[1] for t in tokens[exponent_at + 1:] if t[0] == "lit")
    return f"{text}E{mark}{abs(exponent):0{zeros}d}{tail}"


def _has_digits(tokens) -> bool:
    return any(t[0] in ("d", "general", "at", "exp") for t in tokens)


def number_display(value: Decimal, fmt: Format):
    """(text, hidden) for a valid number under number sections: `hidden` when its digits are not shown."""
    value = round15(value)
    if fmt.ambiguous or fmt.unsupported:
        return general_text(value), False
    sections = fmt.sections
    negative, zero = value < 0, value == 0
    if len(sections) >= 3 and zero:
        section = sections[2]
    elif len(sections) >= 2 and negative:
        section = sections[1]
    else:
        section = sections[0]
    sign = "-" if negative and len(sections) == 1 else ""
    if section.empty:
        return "", not zero
    general = any(t[0] in ("general", "at") for t in section.tokens)
    text = _section_text(section.tokens, abs(value), signed=general and sign == "-")
    if general and sign == "-":
        sign = ""
    hidden = not zero and not _has_digits(section.tokens)
    return (sign + text).strip(" "), hidden


def text_display(fmt: Format, text: str, limit: int = MAX_TEXT) -> tuple[str, bool]:
    """(display, cut): a text cell under the text section of its format, built only up to `limit` characters;
    the text itself when there is no text section."""
    section = fmt.text_section()
    if section is None:
        return text, False
    parts, size = [], 0
    for token in section.tokens:
        if token[0] == "at":
            piece = text
        elif token[0] == "lit":
            piece = token[1]
        else:
            continue
        room = limit - size
        if len(piece) > room:
            parts.append(piece[:max(room, 0)])
            return "".join(parts), True
        parts.append(piece)
        size += len(piece)
    return "".join(parts), False


# -- dates ---------------------------------------------------------------------------------

_BASE_1900 = date(1899, 12, 30).toordinal()
_BASE_1899 = date(1899, 12, 31).toordinal()
_BASE_1904 = date(1904, 1, 1).toordinal()
_LAST = date.max.toordinal()


def _date_text(day: int, system: int) -> str | None:
    if system == 1904:
        if day < 0:
            return None
        ordinal = _BASE_1904 + day
    else:
        if day < 1:
            return None
        if day == 60:
            return "1900-02-29"
        ordinal = (_BASE_1899 if day < 60 else _BASE_1900) + day
    if ordinal > _LAST:
        return None
    return date.fromordinal(ordinal).isoformat()


def _clock(fmt: Format, seconds: Decimal) -> str:
    """The units the format shows, from a number of seconds already rounded to its fraction digits."""
    places = fmt.fraction_digits
    whole = int(seconds)
    tail = ""
    if fmt.seconds:
        tail = f":{whole % 60:02d}" + (f".{int((seconds - whole) * 10 ** places):0{places}d}" if places else "")
    if fmt.elapsed:
        if fmt.elapsed == "h":
            text = f"{whole // 3600}"
            if fmt.minutes:
                text += f":{whole % 3600 // 60:02d}"
        elif fmt.elapsed == "m":
            return f"{whole // 60}" + tail
        else:
            return f"{whole}" + (f".{int((seconds - whole) * 10 ** places):0{places}d}" if places else "")
        return text + tail
    hours, minutes = f"{whole // 3600 % 24:02d}", f"{whole % 3600 // 60:02d}"
    if fmt.seconds:
        return (f"{hours}:{minutes}" if fmt.hours else minutes) + tail
    if fmt.hours and fmt.minutes:
        return f"{hours}:{minutes}"
    return hours if fmt.hours else minutes


def date_display(value: Decimal, fmt: Format, system: int) -> str | None:
    """The display of a date, time or elapsed value, or None when it lies outside what the format can show."""
    if value < 0:
        return None
    places = fmt.fraction_digits
    unit = Decimal(1).scaleb(-places)
    if fmt.elapsed:
        return _clock(fmt, PRECISE.quantize(PRECISE.multiply(value, Decimal(86400)), unit))
    if fmt.has_date and value > Decimal(3_000_000):
        return None
    shows_time = fmt.hours or fmt.minutes or fmt.seconds
    if not shows_time:
        # a date-only format rounds no time: the day is the integer part of the value rounded to the millisecond
        day = int(PRECISE.quantize(PRECISE.multiply(value, Decimal(86_400_000)), Decimal(1)) // 86_400_000)
        text = _date_text(day, system) if fmt.has_date else None
        return text
    day = int(value.to_integral_value(ROUND_FLOOR))
    seconds = PRECISE.quantize(PRECISE.multiply(PRECISE.subtract(value, Decimal(day)), Decimal(86400)), unit)
    if seconds >= 86400:
        day, seconds = day + 1, seconds - 86400
    parts = []
    if fmt.has_date:
        text = _date_text(day, system)
        if text is None:
            return None
        parts.append(text)
    if shows_time:
        parts.append(_clock(fmt, seconds))
    return " ".join(parts)


def format_value(value: Decimal, fmt: Format, system: int):
    """Return (text, class, key, label, range, hidden, unsupported) for a valid number. Displaying a number never
    fails the conversion: an arithmetic error shows it by the `General` rule and counts it as unsupported."""
    exact = round15(value)  # the label of a number is None: the profile writes its canonical form when it needs it
    try:
        if fmt.kind in ("date", "elapsed"):
            text = date_display(value, fmt, system)
            if text is not None:
                return text, "d", value, text, False, False, False
            return general_text(exact), "n", exact, None, True, False, False
        if fmt.plain_general:
            return general_text(exact), "n", exact, None, False, False, False
        text, hidden = number_display(exact, fmt)
        return text, "n", exact, None, False, hidden, fmt.unsupported
    except (ArithmeticError, ValueError):
        return general_text(exact), "n", exact, None, False, False, True
