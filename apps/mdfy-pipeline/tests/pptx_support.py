"""Shared helpers for the PPTX tests: run the reader on bytes and capture its trace."""

import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from memory_os.pptx_reader import read_host_pptx

EVENT = re.compile(r"\[IMP:(\d+)\]\[(\w+)\]\[(\w+)\] (.*)")
SAMPLE = Path(__file__).parent / "fixtures" / "trace_samples" / "pptx.txt"


@dataclass
class Event:
    importance: int
    function: str
    block: str
    facts: dict
    text: str


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.events = []

    def emit(self, record):
        message = record.getMessage()
        found = EVENT.match(message)
        if found:
            facts = dict(item.split("=", 1) for item in found.group(4).split() if "=" in item)
            self.events.append(Event(int(found.group(1)), found.group(2), found.group(3), facts, message))


def convert(tmp_path, data, *, name="deck.pptx", **options):
    """Write bytes under a name, run the reader and return (result, events, digest)."""
    path = Path(tmp_path) / name
    path.write_bytes(data)
    digest = options.pop("digest", None) or hashlib.sha256(data).hexdigest()
    handler = Capture()
    logger = logging.getLogger("memory_os.pptx_reader")
    previous = logger.level
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    try:
        result = read_host_pptx(str(path), digest, **options)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)
    return result, handler.events, digest


def failure(events):
    return next((e for e in events if e.block == "FAILED"), None)


functions: dict = {}


def sample():
    """Parse the trace sample into {(importance, block): (required, optional)}; `functions` names each one's function."""
    table = {}
    functions.clear()
    for line in SAMPLE.read_text().splitlines():
        if not line.startswith("[IMP:"):
            continue
        found = re.match(r"\[IMP:(\d+)\]\[(\w+)\]\[(\w+)\]\s*(.*)", line)
        required, optional = set(), set()
        for token in found.group(4).split():
            (optional if token.startswith("?") else required).add(token.lstrip("?").rstrip("="))
        functions[(int(found.group(1)), found.group(3))] = found.group(2)
        table[(int(found.group(1)), found.group(3))] = (required, optional)
    return table


# -- a loopback page model ---------------------------------------------------------------

import base64  # noqa: E402
import json  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402

from memory_os.model_roles import ModelRoles, Role  # noqa: E402


class Loopback:
    """A loopback Chat Completions server that counts requests and answers through a callable."""

    def __init__(self, answer):
        self.answer = answer
        self.requests = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                owner.requests.append(body)
                content, status = owner.answer(body)
                data = json.dumps({"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.endpoint = f"http://127.0.0.1:{self.server.server_port}/v1"

    def roles(self, **restrictions):
        return ModelRoles(page_role=Role("stub-model", self.endpoint, ""), **restrictions)

    def images(self):
        """The PNG bytes of every request, in order."""
        found = []
        for body in self.requests:
            url = body["messages"][1]["content"][1]["image_url"]["url"]
            found.append(base64.b64decode(url.split(",", 1)[1]))
        return found

    def close(self):
        self.server.shutdown()


def reading(text):
    return json.dumps({"text": text, "claims": [], "credits": []}), 200


def answers_by_picture(table):
    """Answer each request with the text registered for its normalized PNG (by SHA-256)."""
    def answer(body):
        url = body["messages"][1]["content"][1]["image_url"]["url"]
        return reading(table[hashlib.sha256(base64.b64decode(url.split(",", 1)[1])).hexdigest()])
    return answer


def normalized_table(texts):
    """Map the normalized form of each source PNG to its text; the decoder is deterministic."""
    from memory_os import visual_input
    return {hashlib.sha256(visual_input.normalize_picture(png, "image/png").data).hexdigest(): text
            for png, text in texts.items()}


def slow(seconds):
    def answer(body):
        time.sleep(seconds)
        return reading("late")
    return answer
