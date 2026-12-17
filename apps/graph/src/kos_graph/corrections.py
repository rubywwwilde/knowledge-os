"""Directed replacements of a meeting day within one verified passage."""

import json
import re
from collections import defaultdict

from kos_graph import dates
from kos_graph.extraction import quotes
from kos_graph.claims import assertion_key
from kos_graph.session import TIME_NAMES


def directed(quote, old, new, subject=None, day=None):
    """Require a complete affirmative clause. The direction is grammatical."""
    old = re.sub(r"^(?:from|с|со|на|for)\s+", "", old, flags=re.I)
    new = re.sub(r"^(?:to|на)\s+", "", new, flags=re.I)
    if not old or not new:
        return False
    text = " ".join(quotes.plain(quote).split())
    # Accept a leading assertion day only when it agrees with the resolved point.
    if day:
        text = re.sub(rf"^(?:on )?{re.escape(day)}[,:]? +", "", text, flags=re.I)
    a, b = re.escape(old), re.escape(new)
    # The model may have mistaken a deadline or a modal for a title.
    # Accept event nouns or a visibly quoted title, not arbitrary subjects.
    names = [r"(?:the )?(?:meeting|event|forum|congress|conference|session|call|workshop|seminar|summit|appointment|hearing|interview|concert|lecture|webinar|briefing|presentation|ceremony|assembly|review)",
             r"(?:встреч[ауы]|событие|совещание|заседание|мероприятие|конференци[яю]|конгресс|форум|сесси[яю]|созвон|звонок|саммит|семинар|вебинар|лекци[яю]|интервью|презентаци[яю]|концерт|собрание)"]
    if subject and re.fullmatch(r"[\w-]+(?: [\w-]+){0,4}", subject):
        names.append(rf'[«“"]{re.escape(subject)}[»”"]')
    event = "(?:" + "|".join(names) + ")"
    en = r"(?:moved|rescheduled|postponed)"
    ru = r"(?:перенесли|перенес[её]н[аоы]?|перен[её]с|перенесла|переносим)"
    patterns = (
        rf"(?:{event} (?:was |has been )?{en}|we {en} {event}) from {a} to {b}",
        rf"(?:{event} {ru}|{ru} {event}) (?:с|со) {a} на {b}",
        rf"{event},? (?:originally )?scheduled for {a},? (?:is |was |has been )?(?:now )?{en} to {b}",
        rf"{event}(?: с [\w-]+(?: [\w-]+)?)?, которая была назначена на {a}, {ru} на {b}",
    )
    return any(re.fullmatch(pattern + r"[.!]?", text, re.I) for pattern in patterns)


def apply(session, batch, plans):
    groups = defaultdict(list)
    for ci, row in plans:
        if (row["relation_key"] != "date" or row["value_kind"] != "date" or row["origin"] != "model"
                or row["time_kind"] != "holds_at" or row["precision"] != "day" or not row["quote"]):
            continue
        day = row["valid_from"]
        if not row["as_written"] and row["reference_rule"] != "document_date":
            continue
        groups[row["subject_id"], row["unit"], row["byte_range"], row["quote"], day].append(
            (row, batch.claims[ci]["value"]["date"]))
    partial = set()
    if groups and session.run:
        draft = session.store.one("SELECT draft_json FROM draft_drafts WHERE run=? AND status='complete'", (session.run,))
        if draft:
            partial = {f"{start}-{end}" for item in json.loads(draft["draft_json"])["items"]
                       if item.get("partial_clause") and item["kind"] == "date" and item.get("byte_range")
                       for start, end in [item["byte_range"]]}
    count = 0
    for (subject, _, location, quote, day), pair in groups.items():
        if location in partial:
            continue
        if len(pair) != 2 or len({day, *(r["value"] for r, _ in pair)}) != 3:
            continue
        info = session.object_info(subject)
        if not info or not any(session.reg.is_a(t, "meeting") for t in info[1]):
            continue
        (old, a), (new, b) = pair
        if directed(quote, b, a, info[0], day):
            old, new = new, old
        elif not directed(quote, a, b, info[0], day):
            continue
        # The old value first became known on the change day. An unbounded
        # "ends" would backdate that knowledge into every earlier history.
        start = dates.parse_iso(day)
        for row, kind, end in ((old, "starts_and_ends", start), (new, "starts", None)):
            row.update(time_kind=kind, valid_to=day if end else None)
            row["key"], row["core"] = assertion_key(row["subject_id"], "date", ("date", row["value"]),
                                                     start, end, TIME_NAMES[kind], row["content_id"])
        count += 1
    return count
