"""The Lake client: the app's MCP over Streamable HTTP, standard library only, loopback only.

`LakeClient` has the read tools. The write tools exist only on the `LakeWriter` that `guard.open_test_lake` returns.
SPEC-069 adds the text-answer tools `processing` and `read_note` to `LakeClient` through `call_text`.
"""

from __future__ import annotations

import ipaddress
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict

from kos_graph import __version__, fault, log
from kos_graph.errors import (LakeAddressRefused, LakeError, LakeProtocolError, LakeRefused, LakeServerFault, LakeUnreachable)

PROTOCOL = "2025-06-18"
DEADLINE = 30.0
# How long after the client has given a create up the server is still allowed to carry it out: a chosen allowance. The server sets no limit of
# its own here; its 15 s (apps/server/src/SyncHistory.ts) are for a write with `expectedHistoryHead`, which the graph's commands never send.
LATE_WRITE = 15.0
READ_TOOLS = ("get_object", "list_objects", "list_types", "get_properties", "processing", "read_note", "inbox_list")
_GUARD_TOKEN = object()
KEY_VARIABLE = "KOS_GRAPH_MCP_KEY"     # SPEC-362: the access key of this run, when the app has keys on
_KEY_UNREAD = object()
_key = _KEY_UNREAD


def access_key() -> str | None:
    """The key in `KOS_GRAPH_MCP_KEY`, read once: it leaves the environment at the first read, so no child process inherits it."""
    global _key
    if _key is _KEY_UNREAD:
        _key = os.environ.pop(KEY_VARIABLE, "").strip() or None
    return _key


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


# The Mac's proxy and a redirect must never carry the key, or the run, to another address.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


class LakeKeyRefused(LakeError):
    """The app closed this address with access keys (401), or this key is another workspace's (403). Never holds the key."""

    def __init__(self, reason: str, tool: str = "-"):
        super().__init__(reason, tool=tool)
        self.message = KEY_TEXT[reason]


KEY_TEXT = {
    "key_needed": f"the app asks for an access key: make a key for this workspace on the Models page and set {KEY_VARIABLE}",
    "key_unknown": f"the app did not accept the access key in {KEY_VARIABLE}: it was taken away or replaced, or it is not a key of this app",
    "other_key": f"the access key in {KEY_VARIABLE} is for another workspace: use a key made for this one",
}


def check_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    ok = parts.scheme == "http" and host in ("127.0.0.1", "::1", "localhost")
    if ok and host != "localhost":
        ok = ipaddress.ip_address(host).is_loopback
    if not ok:
        raise LakeAddressRefused()
    return url


class HttpTransport:
    """One MCP session: `initialize`, `notifications/initialized`, `tools/call`, `DELETE /mcp`."""

    def __init__(self, url: str, run_id: str):
        self.url = check_url(url)
        self.client_name = f"kos-graph/{run_id}"
        self.session: str | None = None
        self._id = 0
        self._key = access_key()

    def _headers(self, headers: dict) -> dict:
        if self._key:
            headers["authorization"] = "Bearer " + self._key
        return headers

    def _post(self, body: dict, tool: str = "-"):
        headers = self._headers({"content-type": "application/json", "accept": "application/json, text/event-stream"})
        if self.session:
            headers["mcp-session-id"] = self.session
        request = urllib.request.Request(self.url, data=json.dumps(body).encode(), headers=headers, method="POST")
        try:
            with _OPENER.open(request, timeout=DEADLINE) as response:
                self.session = response.headers.get("mcp-session-id") or self.session
                raw = response.read().decode()
                kind = response.headers.get("content-type", "")
        except (socket.timeout, TimeoutError):
            raise _failed(LakeUnreachable(deadline=True, tool=tool)) from None
        except urllib.error.HTTPError as error:
            if error.code == 401 or error.code == 403 and self._key:        # without a key a 403 is the app's refusal of the address, as ever
                reason = "other_key" if error.code == 403 else ("key_unknown" if self._key else "key_needed")
                failure = _failed(LakeKeyRefused(reason, tool=tool))
                print(failure.message, file=sys.stderr)
                raise failure from None
            raise _failed(LakeProtocolError(f"http {error.code}", tool=tool)) from None
        except (urllib.error.URLError, OSError) as error:
            reason = getattr(error, "reason", None)
            failure = LakeUnreachable(deadline=isinstance(reason, (socket.timeout, TimeoutError)), tool=tool)
            failure.unsent = isinstance(reason, ConnectionRefusedError)        # no connection, so the request never left
            raise _failed(failure) from None
        if not raw.strip():
            return None
        if "event-stream" in kind:
            data = [line[5:].strip() for line in raw.splitlines() if line.startswith("data:")]
            if not data:
                raise _failed(LakeProtocolError("empty event stream", tool=tool))
            raw = data[-1]
        try:
            return json.loads(raw)
        except ValueError:
            raise _failed(LakeProtocolError("not json", tool=tool)) from None

    def _rpc(self, method: str, params: dict, tool: str = "-") -> dict:
        self._id += 1
        answer = self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}, tool)
        if not isinstance(answer, dict) or "error" in answer or "result" not in answer:
            raise _failed(LakeProtocolError("rpc error", tool=tool))
        return answer["result"]

    def initialize(self) -> None:
        started = time.perf_counter()
        self._rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                 "clientInfo": {"name": self.client_name, "version": __version__}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        log.event(7, "lake", "LAKE_CONNECTED", protocol=PROTOCOL, client="kos-graph", ms=_ms(started))

    def call_raw(self, tool: str, arguments: dict) -> dict:
        """The tool's whole result: `content`, optional `structuredContent`, `isError`."""
        result = self._rpc("tools/call", {"name": tool, "arguments": arguments}, tool)
        if result.get("isError"):
            text = result["content"][0]["text"] if result.get("content") else ""
            if text == SERVER_FAULT_TEXT:            # SPEC-100: a fault of the server, on a read or a write; logged once here
                raise _failed(LakeServerFault(tool=tool))
            raise LakeRefused(text, tool=tool)
        return result

    def call(self, tool: str, arguments: dict) -> dict:
        result = self.call_raw(tool, arguments)
        if result.get("structuredContent") is not None:
            return result["structuredContent"]
        try:
            return json.loads(result["content"][0]["text"])
        except (KeyError, IndexError, ValueError):
            raise _failed(LakeProtocolError("no structured content", tool=tool)) from None

    def close(self) -> None:
        if not self.session:
            return
        request = urllib.request.Request(self.url, method="DELETE", headers=self._headers({"mcp-session-id": self.session}))
        try:
            _OPENER.open(request, timeout=5).close()
        except Exception:
            pass
        self.session = None


SERVER_FAULT_TEXT = "Tool execution failed due to an internal server error."     # the MCP framework's text for a tool that threw (SPEC-100)


def _failed(error: LakeError) -> LakeError:
    log.event(10, "lake", "LAKE_FAILED", tool=error.fields.get("tool", "-"), reason=error.reason,
              error_class=type(error).__name__)
    error.logged = True
    return error


def changed_nothing(error: LakeError) -> bool:
    """Whether a failed write certainly changed nothing: the app refused it ("A refused call changes nothing"), or the access
    key, which it looks at before anything else, or there was no connection to send it on. A timeout, a dropped connection, a server fault, any
    other HTTP error and an answer that cannot be read prove nothing."""
    return isinstance(error, (LakeRefused, LakeKeyRefused)) or getattr(error, "unsent", False)


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


class LakeClient:
    """Read tools only. `transport` is a stand-in with `initialize()`, `call(tool, args)` and `close()` (tests)."""

    def __init__(self, url: str, run_id: str, transport=None):
        self.url = url
        self.run_id = run_id
        self.transport = transport if transport is not None else HttpTransport(url, run_id)
        self.timings: dict[str, list[float]] = defaultdict(list)
        self._started = False

    def _call(self, tool: str, arguments: dict) -> dict:
        if not self._started:
            self.transport.initialize()
            self._started = True
        started = time.perf_counter()
        try:
            return self.transport.call(tool, arguments)
        finally:
            self.timings[tool].append(time.perf_counter() - started)

    def _read(self, tool: str, **arguments) -> dict:
        if tool not in READ_TOOLS:
            raise ValueError(tool)
        return self._call(tool, arguments)

    def get_object(self, object_id: str) -> dict:
        return self._read("get_object", id=object_id)

    def list_objects(self, type_id: str | None = None) -> list[dict]:
        return self._read("list_objects", **({"typeId": type_id} if type_id else {}))["objects"]

    def list_types(self) -> list[dict]:
        return self._read("list_types")["types"]

    def inbox_list(self) -> dict:
        """The app's answer to the owner's inbox listing: here only to learn whether the server's own graph folder is set up."""
        return self._read("inbox_list")

    def get_properties(self, type_id: str) -> list[dict]:
        return self._read("get_properties", typeId=type_id)["properties"]

    def processing(self, file_ids=None, content_ids=None) -> dict:
        """The pipeline's state of up to 200 versions (SPEC-069): `structuredContent` of the `processing` tool."""
        args = {}
        if file_ids:
            args["fileIds"] = list(file_ids)
        if content_ids:
            args["contentIds"] = list(content_ids)
        return self._read("processing", **args)

    def read_note_page(self, content_id: str, offset: int = 0, max_bytes: int = 1_000_000, note_content_id: str | None = None):
        """One page of a content's note: `(answer, text)`. `answer` is the first text item's JSON; `text` the page (None when the
        pipeline has no note). The tool answers text items and no `structuredContent`."""
        arguments = {"contentId": content_id, "offset": offset, "maxBytes": max_bytes}
        if note_content_id:
            arguments["noteContentId"] = note_content_id
        if not self._started:
            self.transport.initialize()
            self._started = True
        started = time.perf_counter()
        try:
            result = self.transport.call_raw("read_note", arguments)
        finally:
            self.timings["read_note"].append(time.perf_counter() - started)
        items = [c.get("text", "") for c in result.get("content", []) if c.get("type", "text") == "text"]
        try:
            answer = json.loads(items[0])
        except (IndexError, ValueError):
            raise LakeProtocolError("no answer", tool="read_note") from None
        return answer, (items[1] if len(items) > 1 else None)

    def close(self) -> None:
        if self._started:
            self.transport.close()
            self._started = False


class LakeWriter:
    """The write tools. Made only by the guard (or by the marking), so no write precedes the check."""

    def __init__(self, client: LakeClient, token):
        if token is not _GUARD_TOKEN:
            raise TypeError("a LakeWriter is made only by the guard")
        self.client = client

    def _write(self, tool: str, arguments: dict, lake_id=lambda r: None, kind=None, write_key=None) -> dict:
        started = time.perf_counter()
        try:
            result = self.client._call(tool, arguments)
        except LakeRefused as error:
            log.event(10, "lake", "LAKE_FAILED", tool=tool, reason="refused", error_class="LakeRefused")
            error.logged = True
            raise
        fields = {"command": log.command(), "tool": tool, "lake_id": lake_id(result) or arguments.get("id", "-"),
                  "ms": _ms(started)}
        if kind:
            fields["kind"] = kind
        if write_key:
            fields["write_key"] = write_key
        log.event(7, "lake", "LAKE_WRITE", **fields)
        return result

    def create_type(self, name, supertype_id="system:thing", **meta):
        return self._write("create_type", {"name": name, "supertypeId": supertype_id}, lambda r: r["id"], **meta)

    def create_object(self, name, type_id="system:thing", **meta):
        return self._write("create_object", {"name": name, "typeId": type_id}, lambda r: r["id"], **meta)

    def create_property(self, type_id, name, value_kind, expected_type_id=None, **meta):
        args = {"id": type_id, "name": name, "valueKind": value_kind}
        if expected_type_id:
            args["expectedTypeId"] = expected_type_id
        return self._write("create_property", args, lambda r: r["property"]["propertyId"], **meta)

    def add_property(self, type_id, property_id, **meta):
        return self._write("add_property", {"id": type_id, "propertyId": property_id}, **meta)

    def rename(self, object_id, name, **meta):
        return self._write("rename", {"id": object_id, "name": name}, **meta)

    def add_value(self, object_id, property_id, value, **meta):
        result = self._write("add_value", {"id": object_id, "propertyId": property_id, "value": value}, **meta)
        fault.after_value()
        return result

    def replace_value(self, object_id, relation_id, value, **meta):
        return self._write("replace_value", {"id": object_id, "relationId": relation_id, "value": value}, **meta)

    def remove_value(self, object_id, relation_id, **meta):
        return self._write("remove_value", {"id": object_id, "relationId": relation_id}, **meta)

    # SPEC-074 Amendment 6 and SPEC-069 amendment 37: the app's own tools, unchanged
    def set_type(self, object_id, type_id, **meta):
        return self._write("set_type", {"id": object_id, "typeId": type_id}, **meta)

    def trash(self, object_id, **meta):
        return self._write("trash", {"id": object_id}, **meta)

    def restore(self, object_id, **meta):
        return self._write("restore", {"id": object_id}, **meta)


def make_writer(client: LakeClient) -> LakeWriter:
    """For the guard only."""
    return LakeWriter(client, _GUARD_TOKEN)
