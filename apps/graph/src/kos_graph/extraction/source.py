"""Reading notes over the app's MCP for `process` (SPEC-069, steps 2 and 3): the files, their versions, the note in pages."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from kos_graph.errors import LakeProtocolError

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


def fetch_note(client, content_id: str) -> Fetched:
    """The note of a content whole: pages of 1,000,000 bytes joined from offset 0 with `noteContentId` on every later page;
    the bytes' SHA-256 must equal the note content ID."""
    offset, first, chunks, pages = 0, None, [], 0
    answer = {}
    while True:
        answer, text = client.read_note_page(content_id, offset, PAGE, note_content_id=first["contentId"] if first else None)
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
        offset = nxt
    data = b"".join(chunks)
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
