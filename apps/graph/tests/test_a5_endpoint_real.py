"""SPEC-324, Amendment 1, C2: the graph's endpoint check makes the real request. The suite's autouse stand answers for every other test;
here the shared request runs against a loopback server that answers, answers 500, hangs, and is closed."""
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from time import monotonic

import pytest

from kos_graph.extraction import endpoint


@pytest.fixture
def real():
    module = endpoint.load()
    assert module is not None
    return module.check


class Server:
    def __init__(self, status=200, hang=0.0):
        outer = self
        self.paths = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.paths.append(self.path)
                if hang:
                    threading.Event().wait(hang)
                self.send_response(status)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def test_a_server_that_answers_is_up_whatever_it_says_below_500(real):
    for status in (200, 401, 404):
        server = Server(status)
        try:
            assert real(server.url) is None
            assert server.paths == ["/v1/models"]
        finally:
            server.close()


def test_a_server_that_answers_500_is_an_error(real):
    server = Server(503)
    try:
        assert real(server.url) == "endpoint_error"
    finally:
        server.close()


def test_a_server_that_hangs_times_out_in_about_three_seconds(real):
    server = Server(200, hang=6)
    try:
        began = monotonic()
        assert real(server.url) == "endpoint_timeout"
        assert 2.5 < monotonic() - began < 5
    finally:
        server.close()


def test_a_closed_port_is_unreachable(real):
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    assert real(f"http://127.0.0.1:{port}/v1") == "endpoint_unreachable"
