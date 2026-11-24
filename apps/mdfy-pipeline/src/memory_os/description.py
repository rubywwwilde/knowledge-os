"""Validate catalog metadata before it can enter note front matter."""

DOC_TYPES = ["chat", "meeting_notes", "contract", "report", "plan", "letter", "note", "table",
             "calendar", "article", "other"]
TOPIC_LIMIT = 300
SUMMARY_LIMIT = 2000
ENTRY_LIMIT = 120
LIST_LIMITS = {"tags": (1, 12), "people": (0, 60), "organizations": (0, 60), "places": (0, 60)}
LIST_FIELDS = tuple(LIST_LIMITS)


def _string(limit):
    return {"type": "string", "minLength": 1, "maxLength": limit}


PROPERTIES = {
    "doc_type": {"type": "string", "enum": DOC_TYPES},
    "topic": _string(TOPIC_LIMIT),
    "summary": _string(SUMMARY_LIMIT),
    **{key: {"type": "array", "minItems": minimum, "maxItems": maximum, "items": _string(ENTRY_LIMIT)}
       for key, (minimum, maximum) in LIST_LIMITS.items()},
}
DESCRIPTION_SCHEMA = {"type": "object", "properties": PROPERTIES, "required": list(PROPERTIES),
                      "additionalProperties": False}


def _value(text, limit):
    if not isinstance(text, str) or len(text) > limit or any(
        ord(c) < 32 and c not in "\t\n\r" or 127 <= ord(c) <= 159 or 0xd800 <= ord(c) <= 0xdfff for c in text
    ):
        raise ValueError("invalid description value")
    value = " ".join(text.split())
    if not value:
        raise ValueError("empty description value")
    return value


def validate_description(data):
    if not isinstance(data, dict) or data.keys() != PROPERTIES.keys() or data["doc_type"] not in DOC_TYPES:
        raise ValueError("invalid description")
    checked = {"doc_type": data["doc_type"], "topic": _value(data["topic"], TOPIC_LIMIT),
               "summary": _value(data["summary"], SUMMARY_LIMIT)}
    for key, (minimum, maximum) in LIST_LIMITS.items():
        values = data[key]
        if not isinstance(values, list) or not minimum <= len(values) <= maximum:
            raise ValueError("invalid description list")
        if values:
            checked[key] = list(dict.fromkeys(_value(text, ENTRY_LIMIT) for text in values))
    return checked
