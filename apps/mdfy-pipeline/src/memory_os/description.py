"""Validate catalog metadata before it can enter note front matter."""

DOC_TYPES = ["chat", "meeting_notes", "contract", "report", "plan", "letter", "note", "table",
             "calendar", "article", "other"]


def _pieces(limit):
    """A list of pieces of evidence: a row ID of the type request and a passage copied from that row."""
    piece = {"type": "object",
             "properties": {"row": {"type": "string", "minLength": 1, "maxLength": 16},
                            "words": {"type": "string", "minLength": 1, "maxLength": 200}},
             "required": ["row", "words"], "additionalProperties": False}
    return {"type": "array", "items": piece, "minItems": 0, "maxItems": limit}








def _value(text, limit):
    if not isinstance(text, str) or len(text) > limit or any(
        ord(c) < 32 and c not in "\t\n\r" or 127 <= ord(c) <= 159 or 0xd800 <= ord(c) <= 0xdfff for c in text
    ):
        raise ValueError("invalid description value")
    value = " ".join(text.split())
    if not value:
        raise ValueError("empty description value")
    return value




