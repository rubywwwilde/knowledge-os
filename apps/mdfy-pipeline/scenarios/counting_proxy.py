"""A loopback proxy that forwards chat requests to the real endpoint and keeps only counts and digests.

SPEC-013 "Tooling": it serves AC-8 and AC-9. Each request and response is inspected in memory and
dropped. What is kept per request: its mode, the number of images and data parts, and digests (the
whole body, the system text, the user text, the user text without a language sentence, the data
part). Per `scan` response: the digest of its normalized `text`. Never a request or response body.

Use as a library (`CountingProxy`) or as a program: `counting_proxy.py UPSTREAM_BASE OUT.jsonl`, with
`OPENAI_API_KEY` in the environment; it prints one JSON line with its port and runs until stopped.
"""

import json
import os
import sys
from hashlib import sha256
from http.client import HTTPConnection, HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread
from urllib.parse import urlsplit

# The sentence SPEC-013 appends to the user prompt, written here from the specification, not from the product.
SENTENCE = " Write descriptions, claims and summaries in {name}. Transcribe legible text exactly as written, in its own language."
NAMES = {"ru": "Russian", "kk": "Kazakh", "en": "English"}
MODE_PREFIX = {"mixed": "Describe only the illustration", "scan": "Faithfully transcribe readable page text",
               "describe": "Classify the picture and return its content as data"}


def digest(value):
    return sha256(value if isinstance(value, bytes) else value.encode()).hexdigest()


def normalized(text):
    """A `scan` text as the page reader keeps it: line breaks mapped to LF, then trimmed (SPEC-013)."""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def inspect_request(raw):
    """Facts about one request body: counts and digests only."""
    facts = {"body_sha256": digest(raw), "bytes": len(raw)}
    try:
        payload = json.loads(raw)
        messages = payload["messages"]
        system = next(m["content"] for m in messages if m["role"] == "system")
        content = messages[-1]["content"]
    except (ValueError, KeyError, StopIteration, TypeError):
        return {**facts, "mode": "unparsed", "images": 0, "data_parts": 0}
    if not isinstance(system, str):
        return {**facts, "mode": "unparsed", "images": 0, "data_parts": 0}
    parts = content if isinstance(content, list) else [{"type": "text", "text": content}]
    if not all(isinstance(part, dict) and isinstance(part.get("text", ""), str)
               and (part.get("type") != "image_url" or isinstance(part.get("image_url"), dict)
                    and isinstance(part["image_url"].get("url"), str)) for part in parts):
        return {**facts, "mode": "unparsed", "images": 0, "data_parts": 0}
    texts = [p.get("text", "") for p in parts if p.get("type") == "text"]
    images = [p["image_url"]["url"] for p in parts if p.get("type") == "image_url"]
    # The first text part is the prompt; every later text part is a data part (SPEC-013, `describe`).
    text, data = (texts[0] if texts else ""), texts[1:]
    mode = next((m for m, prefix in MODE_PREFIX.items() if text.startswith(prefix)), "other" if images else "text")
    suffix = next((code for code, name in NAMES.items() if text.endswith(SENTENCE.format(name=name))), None)
    base = text[:-len(SENTENCE.format(name=NAMES[suffix]))] if suffix else text
    # The body with the prompt text blanked: the rest of the request (model, schema, system, data part).
    shell = json.loads(raw)
    for part in [p for p in shell["messages"][-1]["content"] if p.get("type") == "text"][:1] if isinstance(content, list) else []:
        part["text"] = ""
    return {**facts, "mode": mode, "images": len(images), "data_parts": len(data),
            "image_sha256": digest("".join(images)) if images else None,
            "data_sha256": digest(data[0]) if data else None,
            "system_sha256": digest(system), "user_text_sha256": digest(text),
            "user_text_base_sha256": digest(base), "language_sentence": suffix,
            "shell_sha256": digest(json.dumps(shell, sort_keys=True)),
            "model": payload.get("model")}


def inspect_response(mode, status, raw):
    """Counts and digests of a response; for `scan` the digest of the normalized `text`."""
    facts = {"status": status, "response_bytes": len(raw)}
    if mode != "scan" or status != 200:
        return facts
    try:
        answer = json.loads(json.loads(raw)["choices"][0]["message"]["content"])
        facts["scan_text_sha256"] = digest(normalized(answer["text"]))
    except (ValueError, KeyError, IndexError, TypeError):
        facts["scan_text_sha256"] = None
    return facts


class CountingProxy:
    def __init__(self, upstream="https://api.openai.com", key=None, *, record_path=None):
        self.upstream = urlsplit(upstream)
        self.key = key if key is not None else os.environ.get("OPENAI_API_KEY", "")
        self.records = []
        self.label = None
        self.lock = Lock()
        self.record_path = record_path
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                facts = inspect_request(raw)
                if facts["mode"] == "unparsed":
                    # A malformed request is answered, not forwarded and not raised on.
                    with proxy.lock:
                        proxy.records.append({"n": len(proxy.records) + 1, "label": proxy.label, "path": self.path,
                                              **facts, "status": 400})
                    self.send_response(400)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                client = HTTPSConnection if proxy.upstream.scheme == "https" else HTTPConnection
                headers = {"Content-Type": "application/json"}
                if proxy.key:
                    headers["Authorization"] = "Bearer " + proxy.key
                status, answer = 502, b""
                try:
                    connection = client(proxy.upstream.hostname, proxy.upstream.port, timeout=240)
                    connection.request("POST", self.path, raw, headers)
                    reply = connection.getresponse()
                    status, answer = reply.status, reply.read()
                    connection.close()
                except OSError as error:
                    facts["forward_error"] = type(error).__name__
                facts.update(inspect_response(facts["mode"], status, answer))
                with proxy.lock:
                    facts = {"n": len(proxy.records) + 1, "label": proxy.label, "path": self.path, **facts}
                    proxy.records.append(facts)
                    if proxy.record_path:
                        with open(proxy.record_path, "a") as out:
                            out.write(json.dumps(facts) + "\n")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        self.thread = Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def take(self, label):
        """The records of one label."""
        with self.lock:
            return [r for r in self.records if r["label"] == label]


def main():
    upstream, out = sys.argv[1], sys.argv[2]
    with CountingProxy(upstream, record_path=out) as proxy:
        print(json.dumps({"port": proxy.port}), flush=True)
        proxy.thread.join()


if __name__ == "__main__":
    main()
