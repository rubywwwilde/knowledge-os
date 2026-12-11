"""A loopback stub server of the tests' own (SPEC-069 amendment 31): raw sockets, a script per connection, and a record of when each
connection was seen closed. Invented bytes only; `close()` leaves no thread and no socket."""

from __future__ import annotations

import select
import socket
import threading
import time


class Stub:
    """Listens on loopback. For each connection `script(conn_state)` yields `(delay_seconds, bytes_or_None)` steps: wait the delay (watching
    for the client's close), then send the bytes. When the script ends the stub holds the connection until the client closes it."""

    def __init__(self, script, family=socket.AF_INET, host="127.0.0.1"):
        self.script, self.family = script, family
        self.listener = socket.socket(family, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind((host, 0))
        self.listener.listen(8)
        self.port, self.host = self.listener.getsockname()[1], host
        self.accepted_at: list = []
        self.closed_at: list = []
        self.received: list = []          # the request bytes of each connection
        self.stopped = threading.Event()
        self.threads = [threading.Thread(target=self._accept, daemon=True)]
        self.threads[0].start()

    @property
    def netloc(self) -> str:
        return f"[{self.host}]:{self.port}" if ":" in self.host else f"{self.host}:{self.port}"

    def _accept(self):
        self.listener.settimeout(0.2)
        while not self.stopped.is_set():
            try:
                conn, _ = self.listener.accept()
            except (TimeoutError, OSError):
                continue
            worker = threading.Thread(target=self._serve, args=(conn,), daemon=True)
            self.threads.append(worker)
            worker.start()

    def _watch(self, conn, seconds: float, sink: bytearray) -> bool:
        """Waits `seconds`; True when the client closed (or reset) meanwhile."""
        end = time.monotonic() + seconds
        while not self.stopped.is_set():
            left = end - time.monotonic()
            if left <= 0:
                return False
            try:
                ready, _, _ = select.select([conn], [], [], min(left, 0.05))
                if ready:
                    data = conn.recv(65536)
                    if not data:
                        return True
                    sink.extend(data)
            except OSError:
                return True
        return True

    def _serve(self, conn):
        self.accepted_at.append(time.monotonic())
        sink = bytearray()
        self.received.append(sink)
        try:
            closed = False
            for delay, data in self.script():
                if self._watch(conn, delay, sink):
                    closed = True
                    break
                if data is not None:
                    try:
                        conn.sendall(data)
                    except OSError:
                        closed = True
                        break
            while not closed and not self.stopped.is_set():
                closed = self._watch(conn, 0.2, sink)
            self.closed_at.append(time.monotonic())
        finally:
            conn.close()

    def close(self):
        self.stopped.set()
        for t in self.threads:
            t.join(2)
        self.listener.close()


def forever(first: bytes, byte: bytes, every: float = 0.5):
    yield 0, first
    while True:
        yield every, byte


def one_byte_at_a_time(data: bytes, every: float = 0.5):
    for i in range(len(data)):
        yield every, data[i:i + 1]


def silent():
    return iter(())


def answer_after(delay: float, body: bytes):
    head = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n"
    yield delay, head + body


def workers_alive() -> list:
    return [t for t in threading.enumerate() if t.name == "graph-model-call" and t.is_alive()]


def wait_no_workers(limit: float = 1.0) -> bool:
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if not workers_alive():
            return True
        time.sleep(0.02)
    return not workers_alive()
