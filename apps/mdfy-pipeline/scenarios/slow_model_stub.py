"""A loopback model endpoint that answers every request with HTTP 503 after a fixed delay.

    uv run --locked python scenarios/slow_model_stub.py --delay SECONDS [--port PORT] [--log FILE]

It stands in for a text model where a conversion must stay slow and no model behaviour is judged: the
module's text description then ends after one call with `model_refused`, and the version's outcome is
still `ok=true` with `describe_state=failed`. Point the text role at it:
`MEMORY_OS_PAGE_MODEL=stub-model` and `MEMORY_OS_PAGE_ENDPOINT=http://127.0.0.1:PORT/v1` (a loopback `http`
endpoint takes no key).

The first line of standard output is `{"ready": true, "base_url": ..., "port": ...}`. Each request adds
one JSON line to `--log` (default: standard error) when it arrives (`request`) and when it is answered
(`answered`), with a count and a time, never the request's content.
"""

import argparse
import json
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from time import monotonic, sleep, time

STARTED = monotonic()


class Stub(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, delay, log):
        super().__init__(("127.0.0.1", port), Handler)
        self.delay, self.log, self.count = delay, log, 0
        self.lock = threading.Lock()

    def note(self, event, number):
        with self.lock:
            self.log.write(json.dumps({"event": event, "call": number, "at": round(time(), 3),
                                       "since_start_s": round(monotonic() - STARTED, 3)}) + "\n")
            self.log.flush()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)  # the content is neither kept nor logged
        with self.server.lock:
            self.server.count += 1
            number = self.server.count
        self.server.note("request", number)
        sleep(self.server.delay)
        body = b'{"error": {"message": "unavailable"}}'
        try:
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass  # the caller gave up first
        self.server.note("answered", number)

    do_GET = do_POST


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--delay", type=float, required=True, help="seconds before each 503")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--log", help="file for the request log; default standard error")
    arguments = parser.parse_args(argv)
    if arguments.delay < 0:
        parser.error("--delay must not be negative")
    log = open(arguments.log, "a") if arguments.log else sys.stderr
    server = Stub(arguments.port, arguments.delay, log)
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown, daemon=True).start())
    port = server.server_port
    print(json.dumps({"ready": True, "base_url": f"http://127.0.0.1:{port}/v1", "port": port}), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
