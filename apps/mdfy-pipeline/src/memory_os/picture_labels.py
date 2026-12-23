"""The words of a picture's place in a note, kept in one place so that the writer and the readers of the note cannot drift apart.

Standard library only."""

import re

NOT_KEPT = "image not kept in this note; see page {page} of the original"
# A line the converter wrote for a picture whose image was left out: `*Picture 7 (image not kept ...)*`.
NOT_KEPT_LINE = re.compile(r"^\s*\*.*\(" + re.escape(NOT_KEPT).replace(r"\{page\}", r"[0-9]+") + r"\)\*\s*$")


def not_kept_words(page):
    return NOT_KEPT.format(page=page)
