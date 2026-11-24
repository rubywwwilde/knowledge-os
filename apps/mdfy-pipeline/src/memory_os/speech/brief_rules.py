"""The two speech Brief rules that need no model code: size caps and the kind check."""

BRIEF_ROWS = 12
CONTENTS_ROWS = 24


def caps(transcript_bytes):
    """Return the most Brief rows and Contents rows a transcript of this size may publish."""
    return (min(BRIEF_ROWS, 2 + transcript_bytes // 1000),
            min(CONTENTS_ROWS, 2 + transcript_bytes // 500))


def matched_kinds(brief_rows, outcome_rows):
    """Keep a Brief kind only where a published outcome of that kind shares a statement span.

    Rows are `(kind, statement_spans)` with spans `(segment ordinal, start, end)`. Returns the
    kinds to publish, in row order, and how many were dropped.
    """
    by_kind = {}
    for kind, spans in outcome_rows:
        by_kind.setdefault(kind, []).extend(spans)
    kept = []
    dropped = 0
    for kind, spans in brief_rows:
        if kind is not None and not any(
                ordinal == other and lo < stop and start < hi
                for ordinal, lo, hi in spans for other, start, stop in by_kind.get(kind, ())):
            kind = None
            dropped += 1
        kept.append(kind)
    return kept, dropped
