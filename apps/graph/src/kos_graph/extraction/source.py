"""Reading notes over the app's MCP for `process` (SPEC-069, steps 2 and 3): the files, their versions, the note in pages."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from kos_graph import log
from kos_graph.errors import LakeNoteUnavailable, LakeProtocolError, LakeRefused

PAGE = 1_000_000
BATCH = 200
# The app's state of a file that is no longer in its folder, or whose folder is not watched any more. It is not processed: its note and the
# facts entered from it stay as they are, and no run reads the note until the file is in a watched folder again.
NOT_WATCHED = "not_watched"
# The states in which the pipeline still has to take the file, so that `processing` shows no note of it whatever `read_note` holds.
TO_COME = frozenset({"queued", "converting", "not_handed_over"})
# The states in which the pipeline did not take the file as it stands now.
NOT_TAKEN = frozenset({"not_read", "not_supported"})
# The reasons that speak of the whole pipeline, not of one version: no other note can be verified either.
PIPELINE_OUT = frozenset({"pipeline_unavailable", "pipeline_starting", "pipeline_down", "pipeline_stopping", "stopping"})


@dataclass
class Fetched:
    content_id: str
    found: bool
    reason: str | None = None
    state: str | None = None
    final: bool = False
    note_content_id: str | None = None
    epoch: int | None = None
    data: bytes = b""
    pages: int = 0


def _note_key(ref):
    if (not isinstance(ref, dict) or type(ref.get("epoch")) is not int or ref["epoch"] < 0
            or not isinstance(ref.get("contentId"), str) or not re.fullmatch("sha256:[a-f0-9]{64}", ref["contentId"])):
        raise LakeProtocolError("note identity", tool="read_note")
    return ref["contentId"], ref["epoch"]


def _identity(answer, cid):
    """Absence is an explicit answer. A temporary failure cannot prove absence or a new version."""
    if not isinstance(answer, dict) or answer.get("contentId", cid) != cid or type(answer.get("found")) is not bool:
        raise LakeProtocolError("content identity", tool="read_note")
    if not answer["found"]:
        if answer.get("reason") not in ("no_note", "file_trashed"):
            raise _unavailable(answer.get("reason"), "read_note")
        return None
    if type(answer.get("final")) is not bool or not isinstance(answer.get("state"), str) or not answer["state"]:
        raise LakeProtocolError("note state", tool="read_note")
    if answer["state"] == "unavailable":
        raise _unavailable(answer.get("why", "unexpected_state"), "read_note")
    return (*_note_key(answer.get("note")), answer["final"], answer["state"])


def _unavailable(reason, tool):
    """The error for a version the app cannot speak of now: its own, unless the reason is the whole pipeline's or none is given."""
    if not isinstance(reason, str) or not reason or reason in PIPELINE_OUT:
        return LakeProtocolError("version unavailable", tool=tool)
    return LakeNoteUnavailable(reason, tool=tool)


def _fresh(client, cid, stop):
    stop()
    answer, _ = client.read_note_page(cid, 0, 4096)
    stop()
    return _identity(answer, cid)


def fetch_note(client, content_id: str, *, planning=False, stop=lambda: None) -> Fetched:
    """The note of a content whole: pages of 1,000,000 bytes joined from offset 0 with `noteContentId` on every later page;
    the bytes' SHA-256 must equal the note content ID."""
    offset, first, chunks, pages = 0, None, [], 0
    answer = {}
    while True:
        stop()
        try:
            answer, text = client.read_note_page(content_id, offset, PAGE, note_content_id=first["contentId"] if first else None)
        except LakeRefused:
            # The error message is not evidence. Check the original note independently.
            if not planning or first is None or _fresh(client, content_id, stop) == pinned:
                raise
            return Fetched(content_id, False, "version_changed", note_content_id=pinned[0], epoch=pinned[1])
        stop()
        if planning:
            key = _identity(answer, content_id)
            if first is not None and key != pinned:
                return Fetched(content_id, False, "version_changed", note_content_id=pinned[0], epoch=pinned[1])
            if key is None:
                return Fetched(content_id, False, "version_changed" if answer["reason"] == "file_trashed" else "no_note")
            if first is None:
                pinned = key
                if not key[2] or key[3] != "ready":
                    return Fetched(content_id, True, state=key[3], final=key[2], note_content_id=key[0], epoch=key[1])
            page = answer.get("page")
            if (not isinstance(page, dict) or page.get("offset", offset) != offset or "next" not in page
                    or not isinstance(text, str) or page.get("bytes", len(text.encode())) != len(text.encode())):
                raise LakeProtocolError("note page", tool="read_note")
        if not answer.get("found"):
            return Fetched(content_id, False, answer.get("reason") or "no_note")
        if first is None:
            first = answer["note"]
            first_answer = answer
        chunks.append((text or "").encode("utf-8"))
        pages += 1
        nxt = (answer.get("page") or {}).get("next")
        if nxt is None:
            break
        if planning and (type(nxt) is not int or nxt <= offset or nxt != offset + len(chunks[-1]) or nxt > 16 * 1024 * 1024):
            raise LakeProtocolError("note offset", tool="read_note")
        offset = nxt
    data = b"".join(chunks)
    if planning and first.get("bytes", len(data)) != len(data):
        raise LakeProtocolError("note length", tool="read_note")
    if "sha256:" + hashlib.sha256(data).hexdigest() != first["contentId"]:
        raise LakeProtocolError("note digest", tool="read_note")
    return Fetched(content_id, True, None, first_answer.get("state"), bool(first_answer.get("final")), first["contentId"],
                   first.get("epoch"), data, pages)


def _find_modified(view) -> str | None:
    if isinstance(view, dict):
        version = view.get("version")
        if isinstance(version, dict) and version.get("modifiedAt"):
            return version["modifiedAt"]
        for value in view.values():
            found = _find_modified(value)
            if found:
                return found
    elif isinstance(view, list):
        for value in view:
            found = _find_modified(value)
            if found:
                return found
    return None


def _file_name(view) -> str | None:
    """The file's name as the app shows it: the object's own `name`, or None when the view has none."""
    obj = view.get("object") if isinstance(view, dict) else None
    name = obj.get("name") if isinstance(obj, dict) else None
    return name.strip() if isinstance(name, str) and name.strip() else None


def file_of(client, content_id: str):
    """`(file ID, modifiedAt, name)` of the content's holder (`_rank`) among the files whose current version it is, read with one `get_object`;
    `(None, None, None)` when no file holds it. The name names the content's object (SPEC-069 amendment 35)."""
    versions = client.processing(content_ids=[content_id]).get("versions", [])
    held = [_rank(v) for v in versions if v.get("contentId") == content_id]
    if not held:
        return None, None, None
    file = min(held)[1]
    view = client.get_object(file)
    return file, _find_modified(view), _file_name(view)


def _rank(row):
    """The order of the files that hold one content: a file in a watched folder before one that is gone from it, then the smallest file ID."""
    return row.get("state") == NOT_WATCHED, row["fileId"]


def list_contents(client) -> list:
    """Every content of the Lake's files with the state of its version: `[{content_id, file_id, state, final}]`, one per
    content (its holder, `_rank`), in file order."""
    files = [o["id"] for o in client.list_objects("system:file") if not o.get("trashed")]
    held = {}
    for i in range(0, len(files), BATCH):
        for v in client.processing(file_ids=files[i:i + BATCH]).get("versions", []):
            cid = v.get("contentId")
            if cid and (cid not in held or _rank(v) < _rank(held[cid])):
                held[cid] = v
    return [{"content_id": cid, "file_id": v["fileId"], "state": v.get("state"), "final": bool(v.get("final"))} for cid, v in held.items()]


def _open_files(client, stop):
    stop()
    files = client.list_objects("system:file")
    stop()
    return {o["id"] for o in files if not o.get("trashed")}


def holders(client, ids, stop):
    """One current version per requested file. An omission alone does not prove removal."""
    stop()
    try:
        result = client.processing(file_ids=ids)
    except LakeRefused:
        # A removed file may refuse the entire list. Narrow only to still-present IDs.
        available = _open_files(client, stop)
        remaining = [file for file in ids if file in available]
        if len(remaining) == len(ids):
            raise
        return holders(client, remaining, stop) if remaining else {}
    stop()
    if not isinstance(result, dict) or not isinstance(result.get("versions"), list):
        raise LakeProtocolError("version list", tool="processing")
    rows = {}
    trashed = result.get("inTrash", [])
    if not isinstance(trashed, list) or any(file not in ids for file in trashed):
        raise LakeProtocolError("trash list", tool="processing")
    trash = set(trashed)
    for row in result["versions"]:
        file = row.get("fileId") if isinstance(row, dict) else None
        if not isinstance(file, str) or file not in ids or file in rows or file in trash or not isinstance(row.get("contentId"), str):
            raise LakeProtocolError("holder identity", tool="processing")
        if not re.fullmatch("sha256:[a-f0-9]{64}", row["contentId"]):
            raise LakeProtocolError("content ID", tool="processing")
        rows[file] = row
    absent = set(ids) - rows.keys() - trash
    if absent and absent.intersection(_open_files(client, stop)):
        raise LakeProtocolError("missing holder evidence", tool="processing")
    return rows


def snapshot(client, files, stop):
    """Keep the first initial holder (`_rank`) across all processing batches and response orders: `{content ID: (gone, file ID)}`, where `gone`
    says that no file of the content is in a watched folder."""
    chosen = {}
    for i in range(0, len(files), BATCH):
        for file, row in holders(client, files[i:i + BATCH], stop).items():
            cid = row["contentId"]
            log.event(7, "extract", "GRAPH_HOLDER_OBSERVED", file_id=log.holder(file), content_id=cid)
            chosen[cid] = min(chosen.get(cid, _rank(row)), _rank(row))
    return chosen


def file_details(client, file, cid, stop):
    stop()
    try:
        view = client.get_object(file)
    except LakeRefused:
        if file not in _open_files(client, stop):
            return None
        raise
    stop()
    obj = view.get("object") if isinstance(view, dict) else None
    if not isinstance(obj, dict) or obj.get("id") != file:
        raise LakeProtocolError("file identity", tool="get_object")
    version = (obj.get("file") or view.get("file") or {}).get("version")
    if version is not None and not version.get("contentId"):
        raise LakeProtocolError("file version", tool="get_object")
    if obj.get("trashed") or (version and version.get("contentId") != cid):
        return None
    return _find_modified(view), _file_name(view)


def standing(client, fetched, file, stop) -> str | None:
    """Why the note that was read may not be entered now, or None when it may: the file still holds the content, and the note is still that note,
    final and ready.

    The app has two answers and takes them from two places. `processing` says where the file stands; `read_note` says what the pipeline holds of
    the content, wherever the file is. So a file that left its folder, is handed over again or was not taken has a state of its own and shows no
    note, beside a note that is still final and ready. That is no conflict: this one note is left. A row that says the pipeline holds the
    file's note and shows none, and a state the app does not have, break the protocol."""
    row = holders(client, [file], stop).get(file)
    if row is None or row["contentId"] != fetched.content_id:
        return "version_changed"
    note = row.get("note")
    state, final = row.get("state", "ready" if note is None else None), row.get("final", True if note is None else None)
    if type(final) is not bool or not state:
        raise LakeProtocolError("version state", tool="processing")
    if state == NOT_WATCHED:             # it was in its folder when it was chosen: the next run finds another holder or leaves it out
        return "version_changed"
    if state == "unavailable":
        raise _unavailable(row.get("why"), "processing")
    expected = (fetched.note_content_id, fetched.epoch, True, "ready")
    if note is not None:
        return None if (*_note_key(note), final, state) == expected else "version_changed"
    try:
        verified = _fresh(client, fetched.content_id, stop)
    except LakeRefused as refused:
        raise LakeNoteUnavailable("refused", tool="read_note") from refused
    if verified != expected:
        return "version_changed"
    if (state, final) == ("ready", True):
        return None
    if state in TO_COME and not final:
        return "not_final"
    if state in NOT_TAKEN:
        raise LakeNoteUnavailable(state, tool="processing")
    raise LakeProtocolError("conflicting version state", tool="processing")
