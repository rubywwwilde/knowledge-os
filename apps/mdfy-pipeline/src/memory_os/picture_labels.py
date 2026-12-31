"""The words of a picture's place in a note, kept in one place so that the writer and the readers of the note cannot drift apart.

Standard library only."""

import re

NOT_KEPT = "image not kept in this note; see page {page} of the original"
PAST_LIMIT = "not read: at most {limit} pictures of a file are read."
# A line the converter wrote for a picture whose image was left out, `*Picture 7 (image not kept ...)*`, or that a limit left unread,
# `*Picture 17 not read: at most 16 pictures ...*`.
NOT_KEPT_LINE = re.compile(r"^\s*\*(?:.*\(" + re.escape(NOT_KEPT).replace(r"\{page\}", r"[0-9]+") + r"\)|Picture (?:[0-9]+ )?"
                           + re.escape(PAST_LIMIT).replace(r"\{limit\}", r"[0-9]+") + r")\*\s*$")


def not_kept_words(page):
    return NOT_KEPT.format(page=page)


def past_limit_words(number, limit):
    """`number` is None for a picture that the reader of the file has no number for."""
    return " ".join(["Picture", *([] if number is None else [str(number)]), PAST_LIMIT.format(limit=limit)])
