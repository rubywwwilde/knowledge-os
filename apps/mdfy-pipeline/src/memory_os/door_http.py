"""Loopback HTTP transport for the pipeline door."""

import hmac
import json
import logging
import re
import select
import socket
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore, Lock, local
from time import monotonic
from urllib.parse import parse_qsl
from uuid import uuid7

from .door import Door, DoorError
from .door import _ref as validate_ref
from .door_health import summary
from .older_methods import listing
from .routes import HINTS

logger = logging.getLogger(__name__)
_MAX_BODY = 65_536
_MAX_QUERY_FIELDS = 4
_DECIMAL = re.compile(r"[0-9]+")
_JSON_MEDIA = re.compile(r'application/json(?:\s*;\s*charset\s*=\s*(?:UTF-8|"UTF-8"))?', re.I | re.ASCII)
_ROUTES = (
    ("submit", "POST", re.compile(r"/v1/notes")),
    ("read", "GET", re.compile(r"/v1/notes/([^/]+)")),
    ("again", "POST", re.compile(r"/v1/notes/([^/]+)/again")),
    ("changes", "GET", re.compile(r"/v1/changes")),
    ("health", "GET", re.compile(r"/v1/health")),
    ("keys", "GET", re.compile(r"/v1/keys")),
    ("status", "GET", re.compile(r"/v1/status")),
    ("items", "GET", re.compile(r"/v1/items")),
    ("lookup", "POST", re.compile(r"/v1/items/lookup")),
    ("queue", "GET", re.compile(r"/v1/queue")),
    ("older", "GET", re.compile(r"/v1/older")),
    ("log", "GET", re.compile(r"/v1/notes/([^/]+)/log")),
)
# Routes that only read: a request for one may carry `X-Log: failures`, and then writes no log line unless it fails.
_READ_ONLY = frozenset({"read", "changes", "health", "keys", "status", "items", "lookup", "queue", "older", "log"})
_DIGEST = re.compile(r"[0-9a-f]{64}")


class _Hold(logging.Filter):
    """Holds this thread's log records while a quiet request runs, and lets the handler drop or replay them."""

    def __init__(self):
        super().__init__()
        self.local = local()

    def filter(self, record):
        held = getattr(self.local, "held", None)
        if held is None or getattr(record, "replayed", False):
            return True
        held.append(record)
        return False

    def start(self):
        self.local.held = []

    def finish(self, replay: bool):
        held, self.local.held = self.local.held, None
        if replay:
            for record in held:
                record.replayed = True
                logging.getLogger(record.name).handle(record)


_hold = _Hold()
# A filter works on the records of the logger it sits on, not on its children's, so the hold sits on the package
# logger and on every module logger that exists when this module loads (the service's own modules are imported by then).
for _name in ("memory_os", "memory_os.door", "memory_os.door_store", "memory_os.reader", "memory_os.cli", __name__,
              *(name for name in logging.root.manager.loggerDict if name.startswith("memory_os."))):
    logging.getLogger(_name).addFilter(_hold)


def _decimal(value: str, code: str) -> int:
    if not _DECIMAL.fullmatch(value):
        raise DoorError(400, code)
    # No supported argument uses more than SQLite's signed 64-bit integer range.
    digits = value.lstrip("0")
    return int(digits or "0") if len(digits) <= 19 else 10**19


def _wait(value: object) -> int:
    if type(value) is not int or not 0 <= value <= 120:
        raise DoorError(400, "invalid_wait")
    return value


_MAX_NAMES = 8
_MAX_NAME_BYTES = 1024
_NAME_FORBIDDEN = re.compile("[\u0000-\u001f\u007f-\u009f\u2028\u2029]")


def _names(value: object) -> tuple[str, ...]:
    """SPEC-113 part 2: the optional `names` of a submission or restart; every malformed value is `400 usage`."""
    if not isinstance(value, list) or len(value) > _MAX_NAMES:
        raise DoorError(400, "usage")
    for name in value:
        if not isinstance(name, str) or not name or name.startswith("/") or _NAME_FORBIDDEN.search(name):
            raise DoorError(400, "usage")
        try:
            size = len(name.encode("utf-8"))
        except UnicodeEncodeError:
            raise DoorError(400, "usage") from None
        if size > _MAX_NAME_BYTES or {".", ".."} & set(name.split("/")):
            raise DoorError(400, "usage")
    return tuple(value)


def _include_fragment_metadata(fields: dict) -> bool:
    value = fields.get("include_fragment_metadata", "0")
    if value not in ("0", "1"):
        raise DoorError(400, "usage")
    return value == "1"


def _path(value: object) -> str:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise DoorError(400, "usage")
    try:
        length = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise DoorError(400, "usage") from None
    if length > 4096:
        raise DoorError(400, "path_too_long")
    return value


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate field")
    return fields


def _json_integer(value: str) -> int:
    # Every integer accepted in a request body is a wait bounded to 120.
    return int(value) if len(value) <= 4 else 121


def _invalid_constant(_value: str) -> None:
    raise ValueError("invalid JSON constant")


class DoorServer(ThreadingHTTPServer):
    """Own the IPv4 listener and the concurrent application-call budget."""

    request_queue_size = 128

    def __init__(self, port: int, token: str, door: Door, stopping: Callable[[], bool]):
        self.token = token.encode("ascii")
        self.door = door
        self.stopping = stopping
        self.slots = BoundedSemaphore(64)
        self._handler_lock = Lock()
        self._handlers = 0
        super().__init__(("127.0.0.1", port), DoorHandler)
        self.timeout = 0.1
        actual = self.server_port
        self.hosts = frozenset((f"127.0.0.1:{actual}", f"localhost:{actual}"))
        self.origins = frozenset(f"http://{host}" for host in self.hosts)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(1.0)
        return connection, address

    def process_request(self, request, client_address):
        with self._handler_lock:
            self._handlers += 1
        try:
            super().process_request(request, client_address)
        except Exception:
            with self._handler_lock:
                self._handlers -= 1
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self._handler_lock:
                self._handlers -= 1

    def drain(self):
        """Let admitted calls reply and reject new calls during the drain window."""
        started = monotonic()
        while monotonic() - started < 2:
            self.handle_request()
            with self._handler_lock:
                if not self._handlers and monotonic() - started >= self.timeout:
                    return

    def handle_error(self, request, client_address):
        # Request-level exceptions are handled without reporting raw socket data.
        logger.error("[IMP:10][handle_error][CONNECTION_FAILED] operation=%s", uuid7())


class DoorHandler(BaseHTTPRequestHandler):
    server: DoorServer
    protocol_version = "HTTP/1.1"
    server_version = "MemoryOS"
    sys_version = ""

    def log_message(self, format, *args):
        # The stdlib's default includes the request target and raw errors.
        pass

    def __getattr__(self, name):
        if name.startswith("do_"):
            return self.dispatch
        raise AttributeError(name)

    def _access(self, operation: str):
        if not self._allowed_header("Host", self.server.hosts):
            raise DoorError(403, "host_not_allowed")
        if self.headers.get_all("Origin") and not self._allowed_header("Origin", self.server.origins):
            raise DoorError(403, "origin_not_allowed")
        logger.info("[IMP:9][_access][LOOPBACK_ACCEPTED] operation=%s", operation)
        authorization = self.headers.get_all("Authorization", [])
        if len(authorization) == 1:
            scheme, _, token = authorization[0].partition(" ")
            if scheme.lower() == "bearer" and hmac.compare_digest(
                token.encode("iso-8859-1"), self.server.token
            ):
                logger.info("[IMP:9][_access][AUTHORIZED] operation=%s", operation)
                return
        raise DoorError(401, "unauthorized")

    def _allowed_header(self, name: str, allowed: frozenset[str]) -> bool:
        values = self.headers.get_all(name, [])
        return len(values) == 1 and values[0] in allowed

    def _route(self):
        # Use the original request target, since BaseHTTPRequestHandler normalizes leading //.
        target = self.requestline.split()[1]
        path, _, query = target.partition("?")
        for name, method, pattern in _ROUTES:
            match = pattern.fullmatch(path)
            if match:
                if self.command != method:
                    raise DoorError(405, "method_not_allowed")
                return name, match.groups(), query
        raise DoorError(404, "unknown_endpoint")

    def _query(self, query: str, allowed: set[str]) -> dict[str, str]:
        try:
            pairs = parse_qsl(
                query, keep_blank_values=True, strict_parsing=True, errors="strict",
                max_num_fields=_MAX_QUERY_FIELDS,
            )
        except ValueError:
            raise DoorError(400, "usage") from None
        fields = dict(pairs)
        if len(fields) != len(pairs) or fields.keys() - allowed:
            raise DoorError(400, "usage")
        return fields

    def handle_expect_100(self) -> bool:
        # Defer the interim response until access and framing are validated.
        return True

    def _allow_body(self) -> None:
        if self.request_version == "HTTP/1.1" and self.headers.get("Expect", "").lower() == "100-continue":
            self.send_response_only(100)
            self.end_headers()

    def _media_type(self) -> None:
        media = self.headers.get_all("Content-Type", [])
        if len(media) != 1 or not _JSON_MEDIA.fullmatch(media[0].strip()):
            raise DoorError(415, "unsupported_media_type")

    def _read_exact(self, length: int) -> bytes:
        data = self.rfile.read(length)
        if len(data) != length:
            raise ValueError("incomplete body")
        return data

    def _chunk_line(self) -> bytes:
        line = self.rfile.readline(1025)
        if len(line) > 1024 or not line.endswith(b"\r\n"):
            raise ValueError("invalid chunk framing")
        return line[:-2]

    def _read_chunked(self) -> bytes:
        body = bytearray()
        while True:
            size, _, _ = self._chunk_line().partition(b";")
            if not re.fullmatch(rb"[0-9a-fA-F]+", size):
                raise ValueError("invalid chunk size")
            length = int(size, 16)
            if not length:
                break
            if not body:
                self._media_type()
            if len(body) + length > _MAX_BODY:
                raise DoorError(413, "request_too_large")
            body.extend(self._read_exact(length))
            if self._read_exact(2) != b"\r\n":
                raise ValueError("invalid chunk framing")
        for _ in range(64):
            trailer = self._chunk_line()
            if not trailer:
                return bytes(body)
            if b":" not in trailer:
                break
        raise ValueError("invalid chunk trailers")

    def _raw_body(self) -> bytes:
        encodings = self.headers.get_all("Transfer-Encoding", [])
        lengths = self.headers.get_all("Content-Length", [])
        if encodings:
            if lengths or len(encodings) != 1 or encodings[0].strip().lower() != "chunked":
                raise DoorError(400, "usage")
            self._allow_body()
            return self._read_chunked()
        if len(lengths) > 1:
            raise DoorError(400, "usage")
        length = _decimal(lengths[0], "usage") if lengths else 0
        if not length:
            return b""
        self._media_type()
        if length > _MAX_BODY:
            raise DoorError(413, "request_too_large")
        self._allow_body()
        return self._read_exact(length)

    def _body(self, allowed: set[str], *, required: bool) -> dict:
        try:
            raw = self._raw_body()
            if not raw and not required:
                return {}
            body = json.loads(
                raw.decode("utf-8"), object_pairs_hook=_object,
                parse_constant=_invalid_constant, parse_int=_json_integer,
            )
        except (OSError, ValueError, RecursionError):
            raise DoorError(400, "usage") from None
        if not isinstance(body, dict) or body.keys() - allowed:
            raise DoorError(400, "usage")
        return body

    def _disconnected(self) -> bool:
        try:
            ready, _, _ = select.select([self.connection], [], [], 0)
            return bool(ready) and not self.connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return True

    def _call(self, route: str, arguments: tuple[str, ...], query: str, operation: str):
        door = self.server.door
        if route == "submit":
            self._query(query, set())
            body = self._body({"path", "wait_seconds", "format", "expected_sha256", "submission_id", "names"},
                               required=True)
            names = _names(body["names"]) if "names" in body else None
            hint = body.get("format")
            submission_id = body.get("submission_id")
            if ("submission_id" in body and not isinstance(submission_id, str)
                    or ("format" in body or "expected_sha256" in body and submission_id is None)
                    and (not isinstance(hint, str) or hint not in HINTS)):
                raise DoorError(400, "usage")
            return door.submit(_path(body.get("path")), _wait(body.get("wait_seconds", 0)),
                               operation, self._disconnected, format=hint,
                               expected_sha256=body.get("expected_sha256"), submission_id=submission_id, names=names)
        if route == "read":
            fields = self._query(query, {"wait_seconds", "submission_id", "include_fragment_metadata"})
            ref = validate_ref(arguments[0])
            wait = _wait(_decimal(fields.get("wait_seconds", "0"), "invalid_wait"))
            return door.get(ref, wait, operation, self._disconnected, submission_id=fields.get("submission_id"),
                            include_fragment_metadata=_include_fragment_metadata(fields))
        if route == "again":
            self._query(query, set())
            body = self._body({"wait_seconds", "step", "names", "renewal"}, required=False)
            if type(body.get("renewal", False)) is not bool:
                raise DoorError(400, "usage")
            names = _names(body["names"]) if "names" in body else None
            ref = validate_ref(arguments[0])
            return door.again(ref, _wait(body.get("wait_seconds", 0)), operation, self._disconnected,
                              step=body.get("step", "full"), names=names, renewal=body.get("renewal", False))
        if route == "items":
            fields = self._query(query, {"after", "limit", "include_fragment_metadata"})
            return door.items(_decimal(fields.get("after", "0"), "invalid_cursor"),
                              _decimal(fields.get("limit", "200"), "invalid_limit"), operation,
                              include_fragment_metadata=_include_fragment_metadata(fields))
        if route == "lookup":
            self._query(query, set())
            body = self._body({"sha256"}, required=True)
            digests = body.get("sha256")
            if (not isinstance(digests, list) or not 1 <= len(digests) <= 200
                    or any(not isinstance(item, str) or not _DIGEST.fullmatch(item) for item in digests)):
                raise DoorError(400, "usage")
            return door.lookup(digests, operation)
        if route == "queue":
            fields = self._query(query, {"limit"})
            return door.queue_view(_decimal(fields.get("limit", "200"), "invalid_limit"), operation)
        if route == "log":
            fields = self._query(query, {"after_event", "limit"})
            return door.log(validate_ref(arguments[0]), _decimal(fields.get("after_event", "0"), "invalid_cursor"),
                            _decimal(fields.get("limit", "200"), "invalid_limit"), operation)
        if route == "changes":
            fields = self._query(query, {"after_event", "limit", "item", "include_fragment_metadata"})
            cursor = _decimal(fields.get("after_event", "0"), "invalid_cursor")
            limit = _decimal(fields.get("limit", "200"), "invalid_limit")
            return door.changes(cursor, limit, fields.get("item"), operation,
                                include_fragment_metadata=_include_fragment_metadata(fields))
        if route == "older":
            asked = self._query(query, {"when_idle"}).get("when_idle", "0")
            if asked not in {"0", "1"}:
                raise DoorError(400, "usage")
            return listing(door, operation, asked == "1")
        self._query(query, set())
        if route == "health":
            return summary(door)
        if route == "keys":
            return door.waiting_keys(operation)
        return door.status(operation)

    def _respond(self, status: int, operation: str, fields: dict):
        payload = json.dumps({"operation": operation, **fields}, ensure_ascii=False, allow_nan=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("X-Operation-Id", operation)
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(payload)
        except OSError as error:
            logger.info("[IMP:8][_respond][DISCONNECTED] operation=%s error_class=%s",
                        operation, type(error).__name__)
        else:
            logger.info("[IMP:9][_respond][REPLIED] operation=%s status=%s bytes=%s",
                        operation, status, len(payload))

    def _error(self, status: int, code: str, operation: str, message: str | None = None):
        logger.info("[IMP:9][_error][REFUSED] operation=%s status=%s reason=%s",
                    operation, status, code)
        self._respond(status, operation, {"result": None, "errors": [{"code": code, "message": message or code}]})

    def send_error(self, code, message=None, explain=None):
        # Raw protocol parse errors can contain request bytes and can arrive before headers.
        self.close_connection = True
        if self.request_version == "HTTP/0.9":
            self.request_version = "HTTP/1.0"
        self._error(400, "usage", str(uuid7()))

    def dispatch(self):
        operation = str(uuid7())
        self.close_connection = True
        admitted = False
        quiet_values = self.headers.get_all("X-Log", [])
        quiet = quiet_values == ["failures"]
        failed = True
        if quiet:
            _hold.start()
        logger.info("[IMP:8][dispatch][REQUEST_RECEIVED] operation=%s", operation)
        try:
            if self.request_version == "HTTP/0.9":
                self.request_version = "HTTP/1.0"
            self._access(operation)
            if self.server.stopping():
                raise DoorError(503, "stopping")
            admitted = self.server.slots.acquire(blocking=False)
            if not admitted:
                raise DoorError(503, "door_busy")
            route, arguments, query = self._route()
            logger.info("[IMP:9][dispatch][ROUTE_SELECTED] operation=%s route=%s", operation, route)
            if quiet_values and (not quiet or route not in _READ_ONLY):
                raise DoorError(400, "usage")
            self._respond(200, operation, self._call(route, arguments, query, operation))
            failed = False
        except DoorError as error:
            self._error(error.status, error.code, operation)
        except Exception as error:
            error_class = type(error).__name__
            logger.error("[IMP:10][dispatch][UNEXPECTED] operation=%s reason=unexpected error_class=%s",
                         operation, error_class)
            self._respond(500, operation, {"result": None, "errors": [{"code": "unexpected", "message": error_class}]})
        finally:
            if admitted:
                self.server.slots.release()
            if quiet:
                # A request that answered 200 leaves no line; any other answer writes every line it held.
                _hold.finish(replay=failed)
