"""A stub provider on 127.0.0.1 for the tests: OpenRouter's `/embeddings` and `/rerank` shapes with invented vectors and scores.

It can be told, per request or for all, to answer slowly, with 429, 500, 401, 302, a wrong shape, or to hang. It records
the method, path, header names and body of every request, and whether `Authorization` held the invented key it expects.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DIMS = 8


def default_vector(text: str, dims: int = DIMS) -> list[float]:
    digest = hashlib.sha256(text.encode()).digest()
    return [digest[k] / 255.0 + 0.01 for k in range(dims)]


def default_score(query: str, document: str) -> float:
    words = set(query.casefold().split())
    return min(1.0, len(words & set(document.casefold().split())) / max(len(words), 1))


def default_check(body: dict) -> dict:
    """A check call (SPEC-325): every numbered statement (and `M`) of the message is `supported`, by the passages it cites, or by
    the first passage when it cites none."""
    content = body["messages"][1]["content"]
    items = []
    for number, cites in re.findall(r"^S(\d+) \(cites ([\d, ]+)", content, re.M):
        items.append({"item": f"S{number}", "verdict": "supported", "reason": "matches", "absence": False,
                      "support": [int(c) for c in cites.split(",")]})
    if re.search(r"^M: ", content, re.M):
        items.append({"item": "M", "verdict": "supported", "reason": "matches", "absence": True, "support": []})
    return {"verdicts": items}


def is_check(body: dict) -> bool:
    return body.get("response_format", {}).get("json_schema", {}).get("name") == "check"


def is_route(body: dict) -> bool:
    """A router call (SPEC-106): a chat call whose system message opens with the router's prompt and that has no response format."""
    messages = body.get("messages") or [{}]
    return not body.get("response_format") and str(messages[0].get("content", "")).startswith("You route a question")


def is_select(body: dict) -> bool:
    """A selection call (SPEC-106): a rerank call whose documents are the lines of graph facts (they end `| current` or
    `| no longer current` before their quote)."""
    docs = body.get("documents") or []
    return bool(docs) and all(re.search(r"\| (?:no longer current|current) — \"", str(doc)) for doc in docs)


def default_route(body: dict) -> str:
    return "search"


def default_chat(body: dict) -> dict:
    """An answer citing the first passage: its first word, quoted."""
    return {"answerable": True, "statements": [{"text": "The notes hold something about it.", "cites": [1]}], "missing": ""}


class Stub:
    def __init__(self, key: str = "sk-invented-key-0001") -> None:
        self.key = key
        self.mode: dict = {}                 # the behaviour of every request: status, delay, retry_after, trickle, wrong
        self.script: list[dict] = []         # behaviours consumed one per request before `mode`
        self.requests: list[dict] = []
        self.embed_fn = default_vector
        self.score_fn = default_score
        self.dims = DIMS
        self.upstream = "Stub_Up"
        self.cost = 4.8e-07
        self.chat_fn = default_chat                # the content of `/chat/completions` from the request body: a dict or a string
        self.chat_cost: float | None = 0.0008
        self.check_fn = default_check               # the content of a check call (its `response_format` is named `check`)
        self.check_cost: float | None = None        # the check's `usage.cost`; None: the same as `chat_cost`
        self.chat_usage: dict | None = None        # the whole `usage` object, in place of the tokens and `chat_cost`
        self.route_fn = default_route               # the content of a router call: a string
        self.finish_reason: str | None = None       # the `finish_reason` of every chat reply (absent when None)
        self.route_usage: dict | None = None        # the whole `usage` of a router call (no `cost` key: no figure)
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                with stub.lock:
                    behaviour = dict(stub.script.pop(0) if stub.script else stub.mode)
                    stub.requests.append({"method": "POST", "path": self.path, "headers": [k for k, _ in self.headers.items()],
                                          "header_values": {k.lower(): v for k, v in self.headers.items()},
                                          "body": body, "auth_ok": self.headers.get("Authorization") == f"Bearer {stub.key}",
                                          "time": time.monotonic()})
                    stub.active += 1
                    stub.max_active = max(stub.max_active, stub.active)
                try:
                    self._answer(body, behaviour)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    with stub.lock:
                        stub.active -= 1

            def _answer(self, body: dict, behaviour: dict) -> None:
                if behaviour.get("reject_documents") and body.get("input") != ["probe"]:
                    behaviour = {"status": 400}          # the probe answers, every batch of documents is refused
                if behaviour.get("hang"):
                    time.sleep(behaviour["hang"])
                    return
                if behaviour.get("delay"):
                    time.sleep(behaviour["delay"])
                status = behaviour.get("status", 200)
                if status == 302:
                    self.send_response(302)
                    self.send_header("Location", "/elsewhere")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if status != 200:
                    data = b'{"error":"x"}'
                    self.send_response(status)
                    if behaviour.get("retry_after") is not None:
                        self.send_header("Retry-After", str(behaviour["retry_after"]))
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if self.path.endswith("/chat/completions"):
                    checking = is_check(body)
                    routing = is_route(body)
                    content = stub.check_fn(body) if checking else stub.route_fn(body) if routing else stub.chat_fn(body)
                    if behaviour.get("wrong") == "text":
                        content = "this is not json"
                    elif not isinstance(content, str):
                        content = json.dumps(content)
                    usage = {"prompt_tokens": 120, "completion_tokens": 40}
                    cost = stub.check_cost if checking and stub.check_cost is not None else stub.chat_cost
                    if cost is not None:
                        usage["cost"] = cost
                    if stub.chat_usage is not None:
                        usage = dict(stub.chat_usage)
                    if routing and stub.route_usage is not None:
                        usage = dict(stub.route_usage)
                    choice = {"message": {"role": "assistant", "content": content}}
                    if stub.finish_reason is not None:
                        choice["finish_reason"] = stub.finish_reason
                    payload = {"choices": [choice], "provider": stub.upstream,
                               "usage": usage}
                    if "raw_body" in behaviour:
                        payload = behaviour["raw_body"]        # a 200 whose body is this JSON value, as it is (SPEC-106 Amendment 7)
                    data = json.dumps(payload).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if self.path.endswith("/embeddings"):
                    texts = body["input"]
                    dims = body.get("dimensions") or stub.dims
                    rows = [{"index": k, "embedding": stub.embed_fn(text, dims)} for k, text in enumerate(texts)]
                    if behaviour.get("wrong") == "short":
                        rows = rows[:-1]
                    payload = {"data": rows, "provider": stub.upstream, "usage": {"prompt_tokens": 5 * len(texts), "cost": stub.cost}}
                else:
                    docs = body["documents"]
                    rows = [{"index": k, "relevance_score": stub.score_fn(body["query"], doc)} for k, doc in enumerate(docs)]
                    rows.sort(key=lambda r: -r["relevance_score"])
                    if behaviour.get("wrong") == "short":
                        rows = rows[:-1]
                    payload = {"results": rows, "provider": stub.upstream, "usage": {"total_tokens": 9, "cost": stub.cost}}
                data = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                trickle = behaviour.get("trickle")
                if trickle:
                    step = max(len(data) // 20, 1)
                    for k in range(0, len(data), step):
                        self.wfile.write(data[k:k + step])
                        self.wfile.flush()
                        time.sleep(trickle / 20)
                else:
                    self.wfile.write(data)

        class Server(ThreadingHTTPServer):
            daemon_threads = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def of(self, path: str) -> list[dict]:
        return [r for r in self.requests if r["path"].endswith(path)]

    def writes(self) -> list[dict]:
        """The chat calls that are not the meaning check: the writer's (and the router's)."""
        return [r for r in self.of("/chat/completions") if not is_check(r["body"])]

    def checks(self) -> list[dict]:
        return [r for r in self.of("/chat/completions") if is_check(r["body"])]
