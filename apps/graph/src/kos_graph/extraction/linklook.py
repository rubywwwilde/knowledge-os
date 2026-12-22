"""The optional link look (SPEC-326 B4): one batched question per note run on the kept links, answered yes, no or unclear.

Off by default (`KOS_GRAPH_LINK_LOOK` unset or false). A `no` or an `unclear` adds the mark `link_look_disagrees` to the link and a review
entry; the answer never removes a link and never replaces the checks of the ends. The question goes to a *looker*, a function from the
rendered text to the model's reply text; this module holds the rendering, the reply's validation, the marking and the log, and no provider
call of its own. A source that offers `link_look(text)` serves as the looker (`looker_for`); today no provider route offers it, so with
the setting on and no looker the run stops with `LinkLookUnavailable` (and `LINK_LOOK refused=1`)."""

from __future__ import annotations

import json
import os

from kos_graph import log

SETTING = "KOS_GRAPH_LINK_LOOK"
ANSWERS = ("yes", "no", "unclear")
MARK = "link_look_disagrees"
MAX_LINKS = 40


def enabled() -> bool:
    return os.environ.get(SETTING, "").strip().lower() in ("1", "true", "yes", "on")


class LinkLookUnavailable(RuntimeError):
    """The setting is on and the source offers no `link_look` call: the run stops with this error rather than skip the look unseen."""


def looker_for(params):
    """The function that asks the model, or None when the setting is off. With the setting on and no such call on the source, raises
    `LinkLookUnavailable` (a clear stop, never a silent `asked=0`)."""
    if not enabled():
        return None
    source = getattr(params, "source", None)
    ask = getattr(source, "link_look", None)
    if not callable(ask):
        log.event(7, "linklook", "LINK_LOOK", run="-", asked=0, answered=0, no=0, unclear=0, failed=0, refused=1)
        raise LinkLookUnavailable(f"{SETTING} is on but the model route offers no link look; switch the setting off or use a route that does")
    return ask


def render(rows: list) -> str:
    """One block per link: its id, the relation, the two ends' names and the quote. `rows` is a list of dicts with those keys."""
    return "\n\n".join(f"{row['id']} | {row['relation']} | {row['left']} -> {row['right']}\n{row['quote']}" for row in rows)


def parse(text: str, ids) -> dict:
    """The valid answers of a reply by link id; any other shape of reply gives none."""
    try:
        data = json.loads(text)
        rows = data["answers"]
    except (ValueError, TypeError, KeyError):
        return {}
    known = set(ids)
    out = {}
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("id") in known and row.get("answer") in ANSWERS and row["id"] not in out:
            out[row["id"]] = row["answer"]
    return out


def look(looker, rows: list, *, run) -> dict:
    """Ask once for at most `MAX_LINKS` rows and return `{id: answer}`; log counts only. With no looker nothing is asked."""
    rows = rows[:MAX_LINKS]
    answers = {}
    failed = 0
    if looker is not None and rows:
        try:
            answers = parse(looker(render(rows)), [r["id"] for r in rows])
        except Exception:        # a failed call leaves every link as it is
            failed = 1
    asked = len(rows) if looker is not None else 0
    log.event(7, "linklook", "LINK_LOOK", run=run, asked=asked, answered=len(answers), no=sum(a == "no" for a in answers.values()),
              unclear=sum(a == "unclear" for a in answers.values()), failed=failed)
    return answers
