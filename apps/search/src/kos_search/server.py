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

from kos_search import log, trace
from kos_search.answer import Answerer
from kos_search.cut import cut_note
from kos_search.embed import VectorEngine
from kos_search.rank import Malformed, check_request, search
from kos_search.rerank import Reranker
from kos_search.store import CUT_VERSION, INDEX_VERSION, Index

CONTRACT = "kos-search/1"
MAX_NOTE_BYTES = 16 * 1024 * 1024
MAX_BODY_BYTES = 64 * 1024 * 1024
CONTENT_ID = re.compile(r"sha256:[0-9a-f]{64}")
PUBLISHER_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
MAX_SQLITE_INTEGER = (1 << 63) - 1
WORKERS = 16


def capabilities() -> dict:
    return {"ordered_publication": True, "fragment_metadata_versions": [1],
            "max_note_request_bytes": MAX_BODY_BYTES, "reader_version": CUT_VERSION}


class HttpError(Exception):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status, self.code = status, code


class Service:
    def __init__(self, index: Index, vectors: VectorEngine, token: str, reranker: Reranker | None = None,
                 answerer: Answerer | None = None) -> None:
        self.index, self.vectors, self.token = index, vectors, token
        self.reranker = reranker or Reranker()
        self.answerer = answerer or Answerer("not_configured", None, index.directory)
        self.started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.stopping = False

    # -- routes ------------------------------------------------------------------------------------------------

    def status(self) -> dict:
        out = {"contract": CONTRACT, "started_at": self.started_at, "index_version": INDEX_VERSION, "cut_version": CUT_VERSION,
               "index": self.index.counts(self.vectors.pending_counts), "vectors": self.vectors.status(),
               "reranker": self.reranker.status(), "answer": self.answerer.description(), "graph": self.answerer.graph.status(),
               "capabilities": capabilities()}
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
        one = query.get("content_id", [None])[0]
        if one is not None and not CONTENT_ID.fullmatch(one):
            raise HttpError(400, "malformed")
        notes, nxt = self.index.list_notes(after, limit, one)
        # Asked for one content, the vector job's state comes beside the row: it says why passages may lack a vector.
        return {"notes": notes, "next": nxt, **({"vectors": self.vectors.status()} if one else {})}

    def put_note(self, content_id: str, body: dict, operation_id: str) -> dict:
        if not CONTENT_ID.fullmatch(content_id) or not isinstance(body, dict):
            raise HttpError(400, "malformed")
        note_id, epoch, markdown = body.get("note_content_id"), body.get("epoch"), body.get("markdown")
        if (set(body) - {"note_content_id", "epoch", "markdown", "publication", "fragment_metadata"}
                or not isinstance(note_id, str) or not CONTENT_ID.fullmatch(note_id)
                or type(epoch) is not int or not 0 <= epoch <= MAX_SQLITE_INTEGER or not isinstance(markdown, str)):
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
        seq = self._publication_seq(body)
        from kos_search.cut import SourceContentMismatch

        try:
            with self.index.note_transaction():
                result, old, cut, wake = self._intake(content_id, note_id, epoch, raw, seq, body)
        except SourceContentMismatch:
            raise HttpError(409, "source_content_mismatch") from None
        if wake:
            self.vectors.wake.set()
        facts = {"operation_id": operation_id, "digest": content_id[7:], "note_sha256": digest, "epoch": epoch}
        trace.emit("INDEX_RESULT", **facts, outcome=result["outcome"], publication_seq=seq or 0)
        if result["outcome"] == "indexed":
            if cut.refusal is not None:
                log.event(9, "put_note", "NOTE_READER_REFUSED", **facts, reader=cut.attempted, reason=cut.refusal)
            log.event(9, "put_note", "NOTE_INDEXED", **facts, reader=cut.reader, units=result["units"],
                      cards=result["cards"], dropped_units=cut.dropped_units, moved_cards=cut.moved_cards,
                      replaced=result["replaced"], elapsed_ms=int((time.monotonic() - started) * 1000))
        elif result["outcome"] == "epoch_updated":
            log.event(9, "put_note", "NOTE_EPOCH_UPDATED", **facts, from_epoch=old["epoch"])
        if seq is not None:
            log.event(9, "put_note", "NOTE_PUBLICATION", **facts, publication_seq=seq, outcome=result["publication_outcome"])
        if "metadata" in result:
            log.event(9, "put_note", "FRAGMENT_METADATA", **facts, metadata_version=1, **result["metadata"])
        return result

    def _publication_seq(self, body):
        if "publication" not in body:
            return None
        publication = body["publication"]
        if not isinstance(publication, dict) or set(publication) != {"publisher_id", "seq"}:
            raise HttpError(400, "malformed")
        publisher, seq = publication["publisher_id"], publication["seq"]
        if (not isinstance(publisher, str) or not PUBLISHER_ID.fullmatch(publisher)
                or type(seq) is not int or not 1 <= seq <= MAX_SQLITE_INTEGER):
            raise HttpError(400, "malformed")
        if publisher != self.index.publisher_id:
            raise HttpError(409, "publisher_mismatch")
        return seq

    @staticmethod
    def _note_result(row, outcome="unchanged", *, replaced=False):
        return {"outcome": outcome, "replaced": replaced, "reader": row["reader"],
                "reader_refusal": row["reader_refusal"], "units": row["units"], "cards": row["cards"]}

    def _intake(self, content_id, note_id, epoch, raw, seq, body):
        index = self.index
        old = index.note_row(content_id)
        old_seq = old["publication_seq"] if old is not None else None
        same = old is not None and old["note_content_id"] == note_id
        if seq is not None and old_seq is not None and seq == old_seq and not same:
            raise HttpError(409, "publication_conflict")
        if old is not None and (
            seq is not None and old_seq is not None and seq < old_seq
            or seq is None and (old_seq is not None or epoch < old["epoch"])
        ):
            result = self._note_result(old)
            if seq is not None:
                result["publication_outcome"] = "stale"
            return result, old, None, False

        advance = seq is not None and (old_seq is None or seq > old_seq)
        offered = body.get("fragment_metadata")
        has_offer = "fragment_metadata" in body
        cut = None
        if not same or (seq is not None and has_offer):
            cut = cut_note(raw, content_id=content_id, note_content_id=note_id,
                           fragment_metadata=offered if seq is not None else None)
        if same:
            next_epoch = (epoch if advance else old["epoch"]) if seq is not None else epoch
            outcome = "unchanged" if next_epoch == old["epoch"] else "epoch_updated"
            if advance or outcome == "epoch_updated":
                index.update_delivery(content_id, next_epoch, seq, clear_refusal=advance)
            wake = False
        else:
            index.write_note(old, content_id, note_id, epoch, len(raw), cut, seq)
            outcome, wake = "indexed", True

        metadata = None
        if has_offer:
            metadata, refresh = self._metadata_result(content_id, old if same else None, seq, offered, cut)
            wake = wake or refresh
        row = index.note_row(content_id)
        result = self._note_result(row, outcome, replaced=not same and old is not None)
        if seq is not None:
            result["publication_outcome"] = "applied" if advance else "unchanged"
        if metadata is not None:
            result["metadata"] = metadata
        return result, old, cut, wake

    def _metadata_result(self, content_id, old, seq, offered, cut):
        index = self.index
        accepted = old["metadata_sha256"] if old is not None else None
        offered_digest = offered.get("sha256") if isinstance(offered, dict) else None
        if not isinstance(offered_digest, str) or not CONTENT_ID.fullmatch(offered_digest):
            offered_digest = None
        verified = cut.metadata_sha256 if cut is not None else None
        refresh = False
        if seq is None:
            outcome, reason = "refused", "ordered_publication_required"
        elif verified is None:
            outcome = "refused"
            if isinstance(offered, dict) and set(offered) == {"version", "sha256", "omitted"} and (
                type(offered["version"]) is int and offered["version"] == 1 and offered_digest
                and offered["omitted"] == "too_large"
            ):
                reason = "metadata_request_too_large"
            else:
                reason = cut.metadata_reason or "metadata_unverified"
        elif accepted == verified:
            outcome, reason = "unchanged", None
            if old["metadata_refused_sha256"] == verified:
                index.record_metadata_refusal(content_id, None, None)
        elif accepted is not None:
            outcome, reason = "conflict", "metadata_conflict"
        else:
            if old is not None:
                refresh = index.refresh_metadata(old, cut)
            index.accept_metadata(content_id, verified, offered["json"])
            outcome, reason, accepted = "accepted", None, verified
        result = {"outcome": outcome}
        if accepted is not None:
            result["accepted_sha256"] = accepted
        if offered_digest is not None:
            result["offered_sha256"] = offered_digest
        if reason is not None:
            result["reason"] = reason
            if seq is not None and offered_digest is not None:
                index.record_metadata_refusal(content_id, offered_digest, reason)
        return result, refresh

    def delete_note(self, content_id: str, operation_id: str) -> dict:
        if not CONTENT_ID.fullmatch(content_id):
            raise HttpError(400, "malformed")
        units = self.index.remove_note(content_id)
        if units is None:
            return {"outcome": "absent", "units": 0}
        log.event(8, "delete_note", "NOTE_REMOVED", operation_id=operation_id, digest=content_id[7:], units=units)
        return {"outcome": "removed", "units": units}

    def retry_vectors(self, operation_id: str) -> dict:
        """`POST /v1/vectors/retry`: the vector job's next probe is now (SPEC-324, A5 `index` retry)."""
        changed = self.vectors.retry_now()
        trace.emit("VECTOR_RETRY_REQUESTED", operation_id=operation_id, changed=changed)
        return {"outcome": "probing" if changed else "nothing_to_probe"}

    def put_holders(self, body) -> dict:
        contents = body.get("contents") if isinstance(body, dict) and set(body) == {"contents"} else None
        if not isinstance(contents, list) or not 1 <= len(contents) <= 1000:
            raise HttpError(400, "malformed")
        items = []
        for entry in contents:
            if (not isinstance(entry, dict) or not {"content_id", "file_ids"} <= set(entry) <= {"content_id", "file_ids", "in_trash", "history_file_ids"}
                    or not isinstance(entry.get("in_trash", False), bool)
                    or not isinstance(entry["content_id"], str) or not CONTENT_ID.fullmatch(entry["content_id"])
                    or not all(isinstance(ids, list) and all(isinstance(f, str) and 1 <= len(f) <= 200 for f in ids)
                               for ids in (entry["file_ids"], entry.get("history_file_ids", [])))):
                raise HttpError(400, "malformed")
            items.append((entry["content_id"], entry["file_ids"], entry.get("in_trash", False), entry.get("history_file_ids", [])))
        self.index.put_holders(items)
        return {"updated": len(items)}

    def search(self, body, operation_id: str) -> dict:
        try:
            result = search(self.index, self.vectors, body, operation_id, self.reranker)
            try:
                # The answer reuses what the page shows (SPEC-091): the request as the search read it, kept in memory.
                self.answerer.cache.put(operation_id, check_request(body), result)
            except Malformed:
                pass
            return result
        except Malformed:
            raise HttpError(400, "malformed") from None

    def answer(self, body, operation_id: str) -> dict:
        def run_search(request: dict, op: str) -> dict:
            return search(self.index, self.vectors, request, op, self.reranker)

        try:
            return self.answerer.answer(body, operation_id, run_search, self.index)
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
                        route = "put_note"
                        result = service.put_note(content_id, self._body(), operation_id)
                    else:
                        route, result = "delete_note", service.delete_note(content_id, operation_id)
                elif method == "PUT" and path == "/v1/holders":
                    route, result = "put_holders", service.put_holders(self._body())
                elif method == "POST" and path == "/v1/vectors/retry":
                    route, result = "vectors_retry", service.retry_vectors(operation_id)
                elif method == "POST" and path == "/v1/search":
                    route = "search"
                    result = service.search(self._body(), operation_id)
                elif method == "POST" and path == "/v1/answer":
                    route = "answer"
                    result = service.answer(self._body(), operation_id)
                else:
                    raise HttpError(404, "not_found")
                self._send(200, result)
            except HttpError as error:
                if route in ("answer", "search", "put_note"):
                    block = {"answer": "ANSWER_REFUSED", "search": "QUERY_FAILED", "put_note": "INDEX_REFUSED"}[route]
                    trace.emit(block, operation_id=operation_id, reason=error.code, http_status=error.status)
                self._send(error.status, {"error": error.code})
            except Exception as error:
                if route == "answer":
                    log.event(10, "answer", "ANSWER_FAILED", operation_id=operation_id, reason="unexpected",
                              error_class=type(error).__name__)
                elif route == "search":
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
