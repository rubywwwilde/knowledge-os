"""The child's HTTP interface `kos-search/1` on loopback (docs/child-interface.md)."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from kos_search import log
from kos_search.cut import cut_note
from kos_search.embed import VectorEngine
from kos_search.rank import Malformed, search
from kos_search.rerank import Reranker
from kos_search.store import CUT_VERSION, INDEX_VERSION, Index

CONTRACT = "kos-search/1"
MAX_NOTE_BYTES = 16 * 1024 * 1024
MAX_BODY_BYTES = 64 * 1024 * 1024
CONTENT_ID = re.compile(r"sha256:[0-9a-f]{64}")
WORKERS = 16


class HttpError(Exception):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status, self.code = status, code


class Service:
    def __init__(self, index: Index, vectors: VectorEngine, token: str, reranker: Reranker | None = None) -> None:
        self.index, self.vectors, self.token = index, vectors, token
        self.reranker = reranker or Reranker()
        self.started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.stopping = False

    # -- routes ------------------------------------------------------------------------------------------------

    def status(self) -> dict:
        out = {"contract": CONTRACT, "started_at": self.started_at, "index_version": INDEX_VERSION, "cut_version": CUT_VERSION,
               "index": self.index.counts(self.vectors.pending_counts), "vectors": self.vectors.status(),
               "reranker": self.reranker.status()}
        return out

    def list_notes(self, query: dict) -> dict:
        after = query.get("after", [None])[0]
        if after is not None and not CONTENT_ID.fullmatch(after):
            raise HttpError(400, "malformed")
        try:
            limit = int(query.get("limit", ["500"])[0])
        except ValueError:
            raise HttpError(400, "malformed") from None
        if not 1 <= limit <= 1000:
            raise HttpError(400, "malformed")
        notes, nxt = self.index.list_notes(after, limit)
        return {"notes": notes, "next": nxt}

    def put_note(self, content_id: str, body: dict, operation_id: str) -> dict:
        if not CONTENT_ID.fullmatch(content_id) or not isinstance(body, dict):
            raise HttpError(400, "malformed")
        note_id, epoch, markdown = body.get("note_content_id"), body.get("epoch"), body.get("markdown")
        if (set(body) - {"note_content_id", "epoch", "markdown"} or not isinstance(note_id, str) or not CONTENT_ID.fullmatch(note_id)
                or type(epoch) is not int or epoch < 0 or not isinstance(markdown, str)):
            raise HttpError(400, "malformed")
        try:
            raw = markdown.encode("utf-8")
        except UnicodeEncodeError:
            raise HttpError(400, "malformed") from None
        if len(raw) > MAX_NOTE_BYTES:
            raise HttpError(413, "too_large")
        digest = hashlib.sha256(raw).hexdigest()
        if "sha256:" + digest != note_id:
            raise HttpError(409, "note_digest_mismatch")
        started = time.monotonic()
        short, note_hex = content_id[7:], digest
        old = self.index.note_row(content_id)
        if old is not None and old["note_content_id"] == note_id:
            if old["epoch"] == epoch:
                outcome = "unchanged"
            else:
                self.index.set_epoch(content_id, epoch)
                outcome = "epoch_updated"
                log.event(9, "put_note", "NOTE_EPOCH_UPDATED", operation_id=operation_id, digest=short,
                          from_epoch=old["epoch"], epoch=epoch, note_sha256=note_hex)
            return {"outcome": outcome, "replaced": False, "reader": old["reader"], "reader_refusal": old["reader_refusal"],
                    "units": old["units"], "cards": old["cards"]}
        cut = cut_note(raw)
        if cut.refusal is not None:
            log.event(9, "put_note", "NOTE_READER_REFUSED", operation_id=operation_id, digest=short, reader=cut.attempted,
                      reason=cut.refusal)
        replaced = self.index.replace_note(content_id, note_id, epoch, len(raw), cut)
        self.vectors.wake.set()
        log.event(9, "put_note", "NOTE_INDEXED", operation_id=operation_id, digest=short, epoch=epoch, note_sha256=note_hex,
                  reader=cut.reader, units=len(cut.units), cards=len(cut.cards), replaced=replaced,
                  elapsed_ms=int((time.monotonic() - started) * 1000))
        return {"outcome": "indexed", "replaced": replaced, "reader": cut.reader, "reader_refusal": cut.refusal,
                "units": len(cut.units), "cards": len(cut.cards)}

    def delete_note(self, content_id: str, operation_id: str) -> dict:
        if not CONTENT_ID.fullmatch(content_id):
            raise HttpError(400, "malformed")
        units = self.index.remove_note(content_id)
        if units is None:
            return {"outcome": "absent", "units": 0}
        log.event(8, "delete_note", "NOTE_REMOVED", operation_id=operation_id, digest=content_id[7:], units=units)
        return {"outcome": "removed", "units": units}

    def put_holders(self, body) -> dict:
        contents = body.get("contents") if isinstance(body, dict) and set(body) == {"contents"} else None
        if not isinstance(contents, list) or not 1 <= len(contents) <= 1000:
            raise HttpError(400, "malformed")
        items = []
        for entry in contents:
            if (not isinstance(entry, dict) or set(entry) != {"content_id", "file_ids"}
                    or not isinstance(entry["content_id"], str) or not CONTENT_ID.fullmatch(entry["content_id"])
                    or not isinstance(entry["file_ids"], list)
                    or not all(isinstance(f, str) and 1 <= len(f) <= 200 for f in entry["file_ids"])):
                raise HttpError(400, "malformed")
            items.append((entry["content_id"], entry["file_ids"]))
        self.index.put_holders(items)
        return {"updated": len(items)}

    def search(self, body, operation_id: str) -> dict:
        try:
            return search(self.index, self.vectors, body, operation_id, self.reranker)
        except Malformed:
            raise HttpError(400, "malformed") from None


def make_handler(service: Service):
    class Handler(BaseHTTPRequestHandler):
        server_version = "kos-search"
        timeout = 30   # an idle connection must not hold a worker
        sys_version = ""

        def log_message(self, *args) -> None:   # the default writes the request line, which may hold a path
            return

        def _send(self, status: int, payload: dict) -> None:
            data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            length = self.headers.get("Content-Length")
            if length is None or not length.isdigit():
                raise HttpError(400, "malformed")
            if int(length) > MAX_BODY_BYTES:
                raise HttpError(413, "too_large")
            data = self.rfile.read(int(length))
            try:
                return json.loads(data.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise HttpError(400, "malformed") from None

        def _handle(self, method: str) -> None:
            operation_id = log.clean_operation_id(self.headers.get("X-Operation-Id"))
            route = "unknown"
            try:
                supplied = self.headers.get("Authorization", "")
                if not hmac.compare_digest(supplied.encode(), f"Bearer {service.token}".encode()):
                    raise HttpError(401, "unauthorized")
                if service.stopping:
                    raise HttpError(503, "stopping")
                parts = urlsplit(self.path)
                path = parts.path
                if method == "GET" and path == "/v1/status":
                    route, result = "status", service.status()
                elif method == "GET" and path == "/v1/notes":
                    route, result = "list_notes", service.list_notes(parse_qs(parts.query))
                elif method in ("PUT", "DELETE") and path.startswith("/v1/notes/"):
                    content_id = unquote(path[len("/v1/notes/"):])
                    if method == "PUT":
                        route, result = "put_note", service.put_note(content_id, self._body(), operation_id)
                    else:
                        route, result = "delete_note", service.delete_note(content_id, operation_id)
                elif method == "PUT" and path == "/v1/holders":
                    route, result = "put_holders", service.put_holders(self._body())
                elif method == "POST" and path == "/v1/search":
                    route, result = "search", service.search(self._body(), operation_id)
                else:
                    raise HttpError(404, "not_found")
                self._send(200, result)
            except HttpError as error:
                self._send(error.status, {"error": error.code})
            except Exception as error:
                if route == "search":
                    log.event(10, "search", "QUERY_FAILED", operation_id=operation_id, reason="unexpected",
                              error_class=type(error).__name__)
                else:
                    log.event(10, "request", "REQUEST_FAILED", operation_id=operation_id,
                              error_class=type(error).__name__)
                try:
                    self._send(500, {"error": "unexpected"})
                except OSError:
                    pass

        def do_GET(self) -> None:
            self._handle("GET")

        def do_PUT(self) -> None:
            self._handle("PUT")

        def do_POST(self) -> None:
            self._handle("POST")

        def do_DELETE(self) -> None:
            self._handle("DELETE")

    return Handler


class PoolServer(HTTPServer):
    """A loopback server whose requests run on a fixed set of threads, so each thread keeps its own read connection."""

    allow_reuse_address = True

    def __init__(self, address, handler) -> None:
        super().__init__(address, handler)
        self.pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="request")

    def process_request(self, request, client_address) -> None:
        self.pool.submit(self._work, request, client_address)

    def _work(self, request, client_address) -> None:
        try:
            self.finish_request(request, client_address)
        except Exception:
            pass
        finally:
            self.shutdown_request(request)

    def server_close(self) -> None:
        super().server_close()
        self.pool.shutdown(wait=True)


def make_server(service: Service, port: int) -> PoolServer:
    return PoolServer(("127.0.0.1", port), make_handler(service))
