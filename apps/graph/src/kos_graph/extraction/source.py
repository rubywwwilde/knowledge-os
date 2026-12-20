"""Reading notes over the app's MCP for `process` (SPEC-069, steps 2 and 3): the files, their versions, the note in pages."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from kos_graph import log
from kos_graph.errors import LakeProtocolError, LakeRefused

PAGE = 1_000_000
BATCH = 200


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
            raise LakeProtocolError("note unavailable", tool="read_note")
        return None
    if (type(answer.get("final")) is not bool or not isinstance(answer.get("state"), str)
            or answer["state"] in ("", "unavailable")):
        raise LakeProtocolError("note state", tool="read_note")
    return (*_note_key(answer.get("note")), answer["final"], answer["state"])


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
    """`(file ID, modifiedAt, name)` of the smallest file ID whose current version is the content, read with one `get_object`;
    `(None, None, None)` when no file holds it. The name names the content's object (SPEC-069 amendment 35)."""
    versions = client.processing(content_ids=[content_id]).get("versions", [])
    ids = sorted(v["fileId"] for v in versions if v.get("contentId") == content_id)
    if not ids:
        return None, None, None
    view = client.get_object(ids[0])
    return ids[0], _find_modified(view), _file_name(view)


def list_contents(client) -> list:
    """Every content of the Lake's files with the state of its version: `[{content_id, file_id, state, final}]`, one per
    content (the smallest file ID), in file order."""
    files = [o["id"] for o in client.list_objects("system:file") if not o.get("trashed")]
    seen, found = set(), []
    for i in range(0, len(files), BATCH):
        for v in client.processing(file_ids=files[i:i + BATCH]).get("versions", []):
            cid = v.get("contentId")
            if cid and cid not in seen:
                seen.add(cid)
                found.append({"content_id": cid, "file_id": v["fileId"], "state": v.get("state"), "final": bool(v.get("final"))})
    return found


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
    """Keep the minimum initial holder across all processing batches and response orders."""
    chosen = {}
    for i in range(0, len(files), BATCH):
        for file, row in holders(client, files[i:i + BATCH], stop).items():
            cid = row["contentId"]
            log.event(7, "extract", "GRAPH_HOLDER_OBSERVED", file_id=log.holder(file), content_id=cid)
            chosen[cid] = min(chosen.get(cid, file), file)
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


def current(client, fetched, file, stop):
    row = holders(client, [file], stop).get(file)
    if row is None or row["contentId"] != fetched.content_id:
        return False
    expected = (fetched.note_content_id, fetched.epoch, True, "ready")
    if row.get("state") == "unavailable":
        raise LakeProtocolError("version unavailable", tool="processing")
    if row.get("note") is None:
        verified = _fresh(client, fetched.content_id, stop)
        if verified == expected and (row.get("state", "ready") != "ready" or row.get("final", True) is not True):
            raise LakeProtocolError("conflicting version state", tool="processing")
        return verified == expected
    if type(row.get("final")) is not bool or not row.get("state"):
        raise LakeProtocolError("version state", tool="processing")
    return (*_note_key(row["note"]), row["final"], row["state"]) == expected
