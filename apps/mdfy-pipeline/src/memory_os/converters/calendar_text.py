"""Passive transcription of iCalendar event properties, without resolving or expanding anything."""

import re
from datetime import datetime
from io import StringIO


_NAME = re.compile(r"[A-Za-z0-9-]+")
_PARAM = re.compile(r';([A-Za-z0-9-]+)=("[^"]*"|[^";:]*)')
_DATE = re.compile(r"[0-9]{8}(?:[Tt][0-9]{6}[Zz]?)?")
_ESCAPES = {"n": "\n", "N": "\n", ",": ",", ";": ";", "\\": "\\"}


def _lines(body):
    # Unfold only SP/HTAB after LF, removing exactly one continuation character.
    line = StringIO()
    for physical in StringIO(body):
        if physical.startswith((" ", "\t")):
            line.write(physical[1:].removesuffix("\n"))
        else:
            if line.tell():
                yield line.getvalue()
            line = StringIO()
            line.write(physical.removesuffix("\n"))
    if line.tell():
        yield line.getvalue()


def _property(line):
    name = _NAME.match(line)
    if not name:
        raise ValueError
    pos = name.end()
    params = {}
    while match := _PARAM.match(line, pos):
        key, value = match.groups()
        if key.upper() in {"TZID", "VALUE", "RANGE", "ENCODING"}:
            if not value or key.upper() in params:
                raise ValueError
            params[key.upper()] = value.strip('"')
        pos = match.end()
        # Unused parameters can carry lists of quoted addresses, each with its own colon.
        while line.startswith(",", pos):
            if not line.startswith('"', pos + 1):
                raise ValueError
            end = line.find('"', pos + 2)
            if end < 0 or key.upper() in params:
                raise ValueError
            pos = end + 1
    if not line.startswith(":", pos):
        raise ValueError
    return name[0].upper(), params, line[pos+1:]


def _when(value, params, name):
    if not _DATE.fullmatch(value):
        return None
    date_only = len(value) == 8
    kind = "DATE" if date_only else "DATE-TIME"
    if params.get("VALUE", kind).upper() != kind:
        return None
    zone = params.get("TZID")
    utc = value.endswith(("Z", "z"))
    if zone is not None and (not zone or date_only or utc):
        return None
    # ISO 8601 allows 24:00:00 to roll into the next day. iCalendar hours stop at 23.
    if not date_only and value[9:11] > "23":
        return None
    try:
        moment = datetime.fromisoformat(value.upper())
    except ValueError:
        return None
    if date_only:
        return moment.date().isoformat() + (" (exclusive)" if name == "DTEND" else "")
    return moment.strftime("%Y-%m-%d %H:%M:%S") + (" UTC" if utc else f" {zone}" if zone else "")


def _fields(name, params, value):
    if not value or "ENCODING" in params:
        return
    if name in {"SUMMARY", "LOCATION", "DESCRIPTION", "STATUS"}:
        yield re.sub(r"\\([nN,;\\])", lambda m: _ESCAPES[m[1]], value).replace("\n", "\n  ")
    elif name in {"RRULE", "EXRULE", "DURATION"}:
        yield value
    elif name in {"DTSTART", "DTEND", "RECURRENCE-ID", "EXDATE", "RDATE"}:
        values = (m[0] for m in re.finditer("[^,]+", value)) if name in {"EXDATE", "RDATE"} else (value,)
        for part in values:
            when = _when(part, params, name)
            if when:
                yield when + (" RANGE=" + params["RANGE"] if "RANGE" in params else "")


def calendar_reading(body: str, budget: int, event=None) -> str:
    """Return a complete suffix within the remaining UTF-8 note budget or nothing."""
    marker = "BEGIN:VCALENDAR\n"
    if body[:len(marker)].upper() != marker:
        return ""
    output = StringIO()
    count = 0

    def append(text):
        nonlocal budget
        budget -= len(text.encode())
        if budget >= 0:
            output.write(text)

    stack = []
    closed = False
    try:
        append("\n\n## Calendar reading (transcribed from the source above)\n")
        for line in _lines(body):
            if closed:
                raise ValueError
            name, params, value = _property(line)
            if name in {"BEGIN", "END"}:
                if not _NAME.fullmatch(value) or ";" in line:
                    raise ValueError
                component = value.upper()
                if name == "END":
                    if not stack or stack.pop() != component:
                        raise ValueError
                    closed = not stack
                else:
                    if len(stack) >= 32 or (component == "VCALENDAR") != (not stack):
                        raise ValueError
                    if component == "VEVENT":
                        if stack != ["VCALENDAR"]:
                            raise ValueError
                        count += 1
                        append(f"\n### Event {count}\n")
                    stack.append(component)
            elif stack == ["VCALENDAR"] and name == "METHOD":
                append(f"\nCalendar METHOD: {value}\n")
            elif stack == ["VCALENDAR", "VEVENT"] and budget >= 0:
                for field in _fields(name, params, value):
                    append(f"- {name}: {field}\n")
                    if budget < 0:
                        break
        if not closed:
            raise ValueError
        outcome = "no_events" if not count else "omitted_limit" if budget < 0 else "rendered"
    except ValueError:
        outcome = "malformed"
    if event is not None:
        event(9, "CALENDAR_READING", outcome=outcome, events=count)
    return output.getvalue() if outcome == "rendered" else ""
