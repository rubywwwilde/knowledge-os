"""The files whose finished note an older method made (methods.py): which they are, and what a start of each would make again.

Nothing here starts one. It costs model time, so the person chooses the hour, and the host starts them one by one through `again`, as a
renewal: a start that takes nothing from the file. A file that would lose something now is listed with the reason and is not started (`refusal`);
one whose new note had less than the old keeps the old (`Door._run_step`) and is listed after the files that were not tried.

A file is older when its reading has no number or a lower one than its kind has now, or when only its description has. A file without a
finished note, or with a start of its own waiting, is not listed: what is made now is made by the present method. Which files are older is
kept in memory (`DoorStore.older`), read once when the store opens and again for each file that changes, so no status read scans the store.
"""
from __future__ import annotations

import json
import logging
import os
from typing import NamedTuple

from . import methods, model_config

logger = logging.getLogger(__name__)


class Older(NamedTuple):
    sha256: str
    epoch: int
    receipt: int
    source: str
    mark: str             # the older part: "convert", or "describe" when the reading is current
    step: str             # what makes it current: "describe" only where the converted text is kept beside it, else "full"
    recording: bool
    pages: tuple | None   # the pages or pictures whose text a page model read, by number; empty when only that there are some is known
    described: bool       # its note has a description
    failed: str | None    # why its last start brought no new note


def load(db, item_id: str | None, base_available) -> dict[str, Older]:
    """The older files; every one, or this one."""
    mark, params = ("", ()) if item_id is None else (" AND item_id = ?", (item_id,))
    found = {}
    for row in db.execute("SELECT item_id, sha256, epoch, receipt, source, kind, convert_model, describe, convert_method, describe_method, "
                          "reread_failed, base_note IS NOT NULL AS based, note_sha256, "
                          "CASE WHEN convert_model IS NOT NULL OR kind = 'media' THEN provenance END AS provenance FROM items WHERE convert = 'done' "
                          "AND describe IS NOT 'waiting' AND note_sha256 IS NOT NULL" + mark, params).fetchall():
        reading, media = methods.READING.get(row["kind"]), row["kind"] == "media"
        if reading is None:
            continue
        if (row["convert_method"] or 0) < reading:
            part, step = "convert", "full"
        elif row["describe"] == "done" and (row["describe_method"] or 0) < methods.DESCRIPTION[methods.described_as(row["kind"])][0]:
            part, step = "describe", "full"
            if (media or row["based"]) and base_available(db.execute("SELECT * FROM items WHERE item_id = ?", (row["item_id"],)).fetchone()):
                step = "describe"
        else:
            continue
        found[row["item_id"]] = Older(row["sha256"], row["epoch"], row["receipt"], row["source"], part, step, media,
                                      _pages(row) if row["convert_model"] is not None else None, _described(row), row["reread_failed"])
    return found


def _pages(row) -> tuple | None:
    from . import door_steps      # it brings every reader, and most stores have no such file

    try:
        return door_steps.page_model_numbers(json.loads(row["provenance"] or "null"), row["convert_model"], row["kind"])
    except (ValueError, TypeError, AttributeError):      # taken for a note that has some, as everywhere (`has_page_model_text`)
        return ()


def _described(row) -> bool:
    """A recording whose last description failed still has the described note: it is not the one that was transcribed."""
    if row["describe"] == "done" or row["kind"] != "media":
        return row["describe"] == "done"
    try:
        return json.loads(row["provenance"] or "{}").get("note_sha256") not in (None, row["note_sha256"])
    except (ValueError, AttributeError):
        return False


def stamp(source: str) -> tuple | None:
    """What of a file changes with its bytes, without reading them; None when it is not there."""
    try:
        found = os.stat(source)
    except OSError:
        return None
    return found.st_ino, found.st_size, found.st_mtime_ns, found.st_ctime_ns


def _speech_refusal(roles) -> str | None:
    """Why a recording cannot be transcribed now. One that is started all the same would wait, or fail, without its text."""
    whisper = getattr(roles, "whisper", None)
    if whisper is None or not whisper[0]:
        return "media_not_configured"
    if getattr(getattr(roles, "effective", None), "text_only", False):
        return "speech_disabled"
    return None if model_config.weights_readable(whisper[0]) else "weights_missing"


def _not_started(door, item_id: str, entry: Older) -> str | None:
    """Why the original kept the last renewal of this file from starting, while it is the same as then."""
    reason, seen = door.not_started.get(item_id, (None, None))
    return reason if reason is not None and seen == stamp(entry.source) else None


def refusal(door, item_id: str, entry: Older) -> tuple[str, str] | None:
    """What a renewal of this file would take from it, as far as that is known before a start, and why: the text of its `pages` and pictures,
    its `speech` or its `description`. Each came from a model that has to be set, allowed for the file, and have its key or its weights now.
    Or its `original` was found to have other bytes, and is the same still."""
    if _not_started(door, item_id, entry) == "source_changed":
        return "original", "source_changed"
    if entry.step == "full" and entry.recording and (reason := _speech_refusal(door.roles)) is not None:
        return "speech", reason
    if entry.step == "full" and entry.pages is not None and (reason := door.roles.pages_refusal(entry.sha256, entry.pages)) is not None:
        return "pages", reason
    refused = door._describe_refusal({"kind": "media" if entry.recording else "text", "sha256": entry.sha256}) if entry.described else None
    return None if refused is None else ("description", refused[1])


def listing(door, operation: str, when_idle: bool = False) -> dict:
    """The older files whose original can be read. `head` is the event number of now: a file that is started from here on stands under a
    higher epoch. `idle` says that the worker has nothing else to do, recordings that wait for their speech model left out; `when_idle`
    asks for the files only then, so that waiting for a long conversion stays cheap."""
    with door.changed:
        door._admitting()
        ctx = door._context()
        held = door._held_media(ctx.running_item)
        idle = (door.taking is None and not ctx.entries and ctx.running_item is None and not door._recover_ids
                and all(row[1] in held for row in ctx.due_rows))
        entries = [(item_id, entry) for item_id, entry in door.store.older.items()
                   if item_id not in door.restarts and entry.sha256 not in door.pending_digests] if idle or not when_idle else []
        head = door.store.head()
    entries = [(item_id, entry._replace(failed=entry.failed or _not_started(door, item_id, entry))) for item_id, entry in entries]
    files = []
    # One that was tried already comes after those that were not, so that the same files never stand before the rest.
    for item_id, entry in sorted(entries, key=lambda found: (found[1].failed is not None, found[1].receipt)):
        if not os.access(entry.source, os.R_OK):
            continue
        part, reason = refusal(door, item_id, entry) or (None, None)
        files.append({"sha256": entry.sha256, "epoch": entry.epoch, "older": entry.mark, "step": entry.step,
                      **({"recording": True} if entry.recording else {}), **({"pages": True} if entry.pages is not None and entry.step == "full" else {}),
                      **({"failed": entry.failed} if entry.failed else {}),
                      **({"refused": reason, "refused_part": part} if reason else {})})
    logger.info("[IMP:8][listing][OLDER_LISTED] operation=%s count=%s missing=%s", operation, len(files), len(entries) - len(files))
    return {"files": files, "head": head, "idle": idle}
