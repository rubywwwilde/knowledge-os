"""Shared helpers for the DOCX tests: generated fictional fixtures and a loopback listener."""

import atexit
import hashlib
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from functools import lru_cache
from pathlib import Path

import docx_fixtures

from memory_os.converters.docx import read_host_docx

ROOT = Path(__file__).resolve().parent.parent
SCENARIO = ROOT / "scenarios" / "read_host_docx.py"


class Listener:
    """A loopback listener that counts every connection made to it."""

    def __init__(self):
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen(16)
        self.socket.settimeout(0.2)
        self.connections = 0
        self.stopped = False
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.socket.getsockname()[1]}"

    def _serve(self):
        while not self.stopped:
            try:
                connection, _ = self.socket.accept()
            except (TimeoutError, OSError):
                continue
            self.connections += 1
            connection.close()


@lru_cache(maxsize=1)
def fixtures():
    """Generate the fixtures once for the whole test run: (directory, listener, sentinel path)."""
    directory = Path(tempfile.mkdtemp(prefix="docx-fixtures-"))
    atexit.register(shutil.rmtree, directory, ignore_errors=True)
    listener = Listener()
    atexit.register(setattr, listener, "stopped", True)
    sentinel = directory / "sentinel.txt"
    sentinel.write_text("SENTINEL-CONTENT-INVENTED", encoding="utf-8")
    target = directory / "fx"
    argv = ["docx_fixtures.py", str(target), "--listener", listener.url, "--sentinel", str(sentinel)]
    old, sys.argv = sys.argv, argv
    try:
        docx_fixtures.main()
    finally:
        sys.argv = old
    return target, listener, sentinel


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(name, **kwargs):
    target, _, _ = fixtures()
    path = target / name
    return read_host_docx(str(path), digest(path), **kwargs)


def run_scenario(path, *extra):
    """Run the scenario in its own process: (exit code, JSON object or None, standard error)."""
    done = subprocess.run([sys.executable, "-B", str(SCENARIO), str(path), digest(path), *extra],
                          capture_output=True, text=True, cwd=ROOT, timeout=600)
    return done.returncode, (json.loads(done.stdout) if done.stdout.strip() else None), done.stderr


def split(markdown):
    header, body = markdown[4:].split("\n---\n\n", 1)
    return header, body


class PageStub:
    """A loopback Chat Completions server that counts page-model requests and answers through a callable."""

    def __init__(self, answer):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        self.answer = answer
        self.requests = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stub.requests.append(body)
                content = stub.answer(len(stub.requests), body)
                data = json.dumps({"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.endpoint = f"http://127.0.0.1:{self.server.server_port}/v1"
        atexit.register(self.server.shutdown)

    def roles(self, **restrictions):
        from memory_os.model_roles import ModelRoles, Role
        return ModelRoles(page_role=Role("stub-model", self.endpoint, ""), **restrictions)


def reading_answer(text):
    return json.dumps({"text": text, "claims": [], "credits": []})


def closed_port_endpoint():
    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    port = holder.getsockname()[1]
    holder.close()
    return f"http://127.0.0.1:{port}/v1"


_MEASURE = (
    "import json, resource, subprocess, sys, time\n"
    "done = subprocess.run(sys.argv[1:], capture_output=True, text=True)\n"
    "usage = resource.getrusage(resource.RUSAGE_CHILDREN)\n"
    "seconds = usage.ru_utime + usage.ru_stime\n"
    "peak = usage.ru_maxrss * (1 if sys.platform == 'darwin' else 1024)\n"
    "print(json.dumps({'code': done.returncode, 'out': done.stdout, 'err': done.stderr, 'seconds': seconds, 'peak': peak}))\n")


def measure_scenario(path):
    """Run the scenario in its own process under a wrapper that reports its processor time (user and system, so
    a busy machine does not count) and peak memory: (exit code, JSON object or None, standard error, seconds,
    peak bytes)."""
    done = subprocess.run([sys.executable, "-B", "-c", _MEASURE, sys.executable, "-B", str(SCENARIO), str(path),
                           digest(path)], capture_output=True, text=True, cwd=ROOT, timeout=600)
    report = json.loads(done.stdout)
    output = json.loads(report["out"]) if report["out"].strip() else None
    return report["code"], output, report["err"], report["seconds"], report["peak"]
