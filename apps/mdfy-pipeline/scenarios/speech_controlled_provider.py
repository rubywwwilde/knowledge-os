"""A controlled text provider for the speech route, for acceptance of SPEC-011 AC-6.

A separate process on loopback. The service reaches it through its ordinary endpoint settings
(`MEMORY_OS_TEXT_ENDPOINT` and `MEMORY_OS_SPEECH_TEXT_ENDPOINT` set to the printed `base_url`, the model
name any token); the service has no switch for it. It serves invented recordings only and keeps no text:
the counts file holds one JSON line per request with the request shape and the action taken.

Modes:
  unavailable          every request answers HTTP 503 (the service reports its refusal reason)
  over-cap-overview    forwards to the real upstream; the first final or editorial answer gets more
                       overview rows than the Brief cap (the answer is an invalid shape). With
                       `--tamper-answers N` the first N such answers are tampered (SPEC-065: the service asks a
                       rejected answer once more, so N = 2 fails the description and N = 1 is absorbed)
  over-cap-chapters    the same for the Contents rows (chapters) of those answers
  review-over-cap      forwards; the first review answer gets Brief rows added beyond the cap, each built
                       from the schema and grounded on a passage of that very request, so that the
                       published count, not the answer's shape, is over the cap
  duplicate-brief      forwards; the first final or editorial answer gets two Brief rows that are identical
                       once the kind check drops the kind of one of them (DEC-011: the writer publishes one)
  duplicate-review     forwards; every review answer removes one Brief row and adds two rows that are identical
                       but for a kind (`goal`, no goal outcome exists) that the kind check drops, so the writer must publish one
  discovery            (SPEC-017) forwards, and applies the discovery options below to discovery requests
                       (response schema with `fragments` or `sections`), by request number or by the SHA-256 of the
                       USER message (a retry shares it, a part of a split window does not):
                         --invalid-discovery-from N [--invalid-discovery-count K]   discovery requests N .. N+K-1
                              (K = 0: every later one) get record 1 made invalid (`summary` blank for `fragments`,
                              `title` blank for `sections`; `--invalid-field` names another field of record 1)
                         --invalid-user-sha256 HEX [--invalid-user-times T]   the first T requests whose user
                              message has that digest (default 1; 2 invalidates the retry too); repeatable
                         --length-discovery N   the reply to discovery request N is cut and finishes `length`
                         --length-final N       the same for the N-th final synthesis request
                         --drop-requests 2,3    the connection of those request numbers (all shapes, counted from
                              1) is closed without a reply
                         --delay S              every reply waits S seconds first
                         --hold-discovery 5,7 --hold-seconds S   (SPEC-017 AC-10) the answer to those discovery requests
                              (counted from 1) is held S seconds after the upstream has answered; with S = 95 the service's own
                              90-second call limit ends the call first
  local-discovery      (SPEC-017 AC-3) no upstream: answers every discovery request locally, the first time a
                       user message is seen with an invalid answer, the second time with a minimal valid one
                       (one fragment at candidate 1, empty lists); the type request of SPEC-071 gets a local answer with no meeting
                       claim; any other request gets 503; `--delay` applies
  unknown-row          (SPEC-017 AC-8) forwards, except that a review request holding native row `rN` anywhere but
                       as its first row, for N in `--unknown-row-from N` .. N + `--unknown-row-count` K - 1 (K
                       default 1), is answered locally with an edit that cites a row the request does not hold, which
                       the source review rejects as `check=unknown_row`; both attempts of a batch get that answer
  passthrough          forwards unchanged and counts (the zero-call check of an unlisted digest, and
                       a success run, use it)

Every forwarding mode can answer from a recording first: `--replay RECORDING` (the file of
`replay_provider.py record`) answers the n-th request whose received bytes have a digest from that digest's n-th
recorded occurrence, and forwards what the recording does not hold. The digest is taken of the bytes as received,
before any `--upstream-model` rewrite, so a recording made through `replay_provider.py` is found again.

The counts file also names, for every review request, the id and the UTF-8 byte length of each native row it holds
(`review_rows`: `[["r1", 812], ...]`; counts only, never text), and the `source` of each answer (`replay` or `upstream`).

The forwarding modes need `--upstream` (a Chat Completions base URL) and the key in the environment
variable named by `--key-env`; the key is never printed. Stdout: one JSON line `{"base_url": ...}`.
"""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from time import sleep
from urllib.parse import urlsplit

from replay_provider import body_bytes, digest_of, read_recording
from sse_completion import reply, strip_stream
from speech_egress_audit import classify

TEXT = "Extra row"


def fill(schema, context, label):
    """A minimal valid value for a JSON schema; evidence objects are grounded on `context`."""
    if "anyOf" in schema:
        options = schema["anyOf"]
        return None if any(o.get("type") == "null" for o in options) else fill(options[0], context, label)
    kind = schema.get("type")
    if kind == "object":
        out = {}
        for key, sub in schema["properties"].items():
            if key == "row" and sub.get("type") == "string":
                out[key] = context["row"]
            elif key == "quote":
                out[key] = context["quote"]
            else:
                out[key] = fill(sub, context, f"{label} {key}")
        return out
    if kind == "array":
        return [fill(schema["items"], context, label) for _ in range(max(1, schema.get("minItems", 0)))]
    if kind == "string":
        if "enum" in schema:
            return schema["enum"][0]
        return f"{TEXT} {label}"[:schema.get("maxLength", 100)]
    if kind == "integer":
        return schema.get("minimum", 0)
    return None


def last_passage(request):
    """(row id, quote) of the last native passage row of a review request."""
    found = None
    for line in request["messages"][1]["content"].splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and {"id", "text"} <= record.keys():
            found = (record["id"], record["text"][:80])
    return found


class Drop(Exception):
    """Close the connection without a reply."""


def request_shape(schema):
    props = schema.get("properties", {})
    if set(props) == {"fragments"}:
        return "discovery"
    if set(props) == {"sections"}:
        return "discovery"
    return classify(schema)


def discovery_family(schema):
    return "fragments" if "fragments" in schema.get("properties", {}) else "sections"


def invalidate(answer, family, field=None):
    """Make record 1 of a discovery answer fail the content check, keeping it valid for the strict schema."""
    rows = answer[family]
    rows[0][field or ("summary" if family == "fragments" else "title")] = " "
    return answer


def minimal_answer(schema, valid=True):
    items = schema["properties"]["fragments"]["items"]
    record = {key: fill(sub, {"row": "", "quote": ""}, key) for key, sub in items["properties"].items()}
    for key, sub in items["properties"].items():
        if sub.get("type") == "array":
            record[key] = []
    record["start"] = 1
    record["title"] = "A passage"
    record["summary"] = "A passage of the invented text." if valid else " "
    return {"fragments": [record]}


def review_rows(request):
    """[(row id, UTF-8 byte length of its text)] of the native rows of a review request: counts, never text."""
    rows = []
    for line in request["messages"][1]["content"].splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and {"id", "text"} <= record.keys():
            rows.append((record["id"], len(record["text"].encode("utf-8"))))
    return rows


def unknown_row_answer(schema):
    """A review answer that adds a Brief row citing a row no request holds (`check=unknown_row`)."""
    row_schema = schema["properties"]["overview"]["items"]["properties"]["row"]
    row = fill(row_schema, {"row": "r0", "quote": "x"}, "unknown")
    if row is None:
        row = fill(row_schema["anyOf"][-1], {"row": "r0", "quote": "x"}, "unknown")
    return {"chapters": [], "overview": [{"id": "new", "edit": "add", "row": row}], "outcomes": [],
            "concepts": [], "catalog": None}


def numbers(text):
    return {int(part) for part in text.split(",") if part} if text else set()


class Provider:
    def __init__(self, args):
        self.args = args
        self.lock = Lock()
        self.count = 0
        self.tampered = False
        self.tampered_answers = 0  # over-cap modes: the final or editorial answers tampered so far
        self.counts = Path(args.counts) if args.counts else None
        self.total = 0
        self.by_shape = {}
        self.users = {}
        self.drops = numbers(args.drop_requests)
        self.holds = numbers(args.hold_discovery)
        self.table = read_recording(args.replay) if args.replay else {}
        self.received = {}
        self.unknown_rows = {f"r{n}" for n in range(args.unknown_row_from, args.unknown_row_from
                                                    + args.unknown_row_count)} if args.unknown_row_from else set()

    def log(self, **fields):
        with self.lock:
            self.count += 1
            row = {"n": self.count, **fields}
            if self.counts:
                with self.counts.open("a") as f:
                    f.write(json.dumps(row) + "\n")

    def forward(self, body):
        upstream = urlsplit(self.args.upstream)
        client = http.client.HTTPSConnection if upstream.scheme == "https" else http.client.HTTPConnection
        connection = client(upstream.hostname, upstream.port, timeout=self.args.timeout)
        headers = {"Content-Type": "application/json"}
        key = os.environ.get(self.args.key_env)
        if key:
            headers["Authorization"] = "Bearer " + key
        try:
            connection.request("POST", upstream.path.rstrip("/") + "/chat/completions", body, headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def answer_for(self, raw):
        """(status, body, source): the recorded answer for the n-th request with these bytes, else the upstream's."""
        digest = digest_of(raw)
        with self.lock:
            occurrence = self.received[digest] = self.received.get(digest, 0) + 1
        found = self.table.get((digest, occurrence))
        if found is not None:
            return found[0], body_bytes(found[1]), "replay"
        return *self.forward(raw), "upstream"

    def tamper(self, request, shape, answer):
        """Return (answer, action) for the first matching request; for the over-cap modes, the first N (`--tamper-answers`)."""
        mode = self.args.mode
        over_cap = mode in ("over-cap-overview", "over-cap-chapters")
        if self.tampered and mode != "duplicate-review" and not over_cap:
            return answer, "unchanged"
        if over_cap and self.tampered_answers >= self.args.tamper_answers:
            return answer, "unchanged"
        if over_cap and shape in ("final", "editorial"):
            self.tampered_answers += 1
            self.tampered = True
            if mode == "over-cap-overview":
                rows = answer["synthesis"]["overview"]
                rows.extend(dict(rows[-1]) for _ in range(self.args.cap_brief + 1 - len(rows)))
                return answer, f"overview_to_{len(rows)}"
            rows = answer["chapters"]
            rows.extend(dict(rows[-1]) for _ in range(self.args.cap_contents + 1 - len(rows)))
            return answer, f"chapters_to_{len(rows)}"
        if mode == "duplicate-brief" and shape in ("final", "editorial"):
            self.tampered = True
            rows = answer["synthesis"]["overview"]
            if len(rows) >= self.args.cap_brief:
                rows.pop()
            first = dict(rows[0])
            first["kind"] = None
            twin = dict(first)
            twin["kind"] = "agreement"   # no agreement outcome exists, so the kind check drops it
            rows[0:1] = [twin, first]
            return answer, "duplicate_brief_pair"
        if mode == "duplicate-review" and shape == "review":
            schema = request["response_format"]["json_schema"]["schema"]
            passage = last_passage(request)
            if passage is None:
                return answer, "no_passage_found"
            context = {"row": passage[0], "quote": passage[1]}
            row_schema = schema["properties"]["overview"]["items"]["properties"]["row"]
            first = fill(row_schema, context, "twin")
            if first is None:
                first = fill(row_schema["anyOf"][-1], context, "twin")
            second = dict(first)
            first["kind"], second["kind"] = None, "goal"
            existing = []
            for line in request["messages"][1]["content"].splitlines():
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and isinstance(record.get("overview"), list):
                    existing = [row["id"] for row in record["overview"] if isinstance(row, dict) and "id" in row]
            edits = [{"id": existing[0], "edit": "remove", "row": None}] if len(existing) > 1 else []
            answer["overview"].extend(edits + [{"id": "new", "edit": "add", "row": first},
                                               {"id": "new", "edit": "add", "row": second}])
            return answer, f"review_pair_added_removed_{len(edits)}"
        if mode == "review-over-cap" and shape == "review":
            schema = request["response_format"]["json_schema"]["schema"]
            passage = last_passage(request)
            if passage is None:
                return answer, "no_passage_found"
            context = {"row": passage[0], "quote": passage[1]}
            row_schema = schema["properties"]["overview"]["items"]["properties"]["row"]
            added = []
            for number in range(self.args.cap_brief + 1):
                row = fill(row_schema, context, str(number))
                if row is None:
                    row = fill(row_schema["anyOf"][-1], context, str(number))
                added.append({"id": "new", "edit": "add", "row": row})
            answer["overview"].extend(added)
            self.tampered = True
            return answer, f"review_added_{len(added)}"
        return answer, "unchanged"

    def handle(self, raw):
        mode = self.args.mode
        if mode == "unavailable":
            self.log(shape="unknown", action="503")
            return 503, b'{"error":"controlled"}'
        request = json.loads(raw)
        schema = request.get("response_format", {}).get("json_schema", {}).get("schema", {})
        shape = request_shape(schema)
        user = hashlib.sha256(request["messages"][1]["content"].encode()).hexdigest()
        with self.lock:
            self.total += 1
            self.by_shape[shape] = number = self.by_shape.get(shape, 0) + 1
            self.users[user] = seen = self.users.get(user, 0) + 1
            total = self.total
        marks = {"request": total, "shape_request": number, "user_sha256": user, "user_occurrence": seen}
        rows = review_rows(request) if shape == "review" else []
        if rows:
            marks["review_rows"] = [list(row) for row in rows]
        # The digest of the bytes as received, before any model rewrite below.
        received = raw
        if total in self.drops:
            self.log(shape=shape, action="dropped", **marks)
            raise Drop
        if mode == "local-discovery":
            if self.args.delay:
                sleep(self.args.delay)
            if set(schema.get("properties", {})) == {"meeting_record", "doc_type"}:
                # The type request (SPEC-071) is answered locally too: no meeting claim, the type the notes carry.
                self.log(shape=shape, action="local_type", **marks)
                return 200, json.dumps({"choices": [{"index": 0, "finish_reason": "stop", "message": {
                    "role": "assistant", "content": json.dumps({"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": "report"})}}]}).encode()
            if shape != "discovery" or discovery_family(schema) != "fragments":
                self.log(shape=shape, action="local_503", **marks)
                return 503, b'{"error":"controlled"}'
            answer = minimal_answer(schema, valid=seen > 1)
            self.log(shape=shape, action="local_valid" if seen > 1 else "local_invalid", **marks)
            return 200, json.dumps({"choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": json.dumps(answer, ensure_ascii=False)}}]}).encode()
        if self.args.delay:
            sleep(self.args.delay)
        if shape == "review" and self.unknown_rows.intersection(row for row, _ in rows[1:]):
            self.log(shape=shape, action="unknown_row", **marks)
            return 200, json.dumps({"choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": json.dumps(unknown_row_answer(schema), ensure_ascii=False)}}]}).encode()
        if self.args.capture_instructions:
            # Our own instruction text (the system message), never the user message or any source text.
            with Path(self.args.capture_instructions).open("a") as f:
                f.write(json.dumps({"shape": shape, "system": request["messages"][0]["content"]}) + "\n")
        if self.args.upstream_model:
            request["model"] = self.args.upstream_model
            raw = json.dumps(request, ensure_ascii=False).encode()
        status, body, source = self.answer_for(received) if self.table else (*self.forward(raw), "upstream")
        marks["source"] = source
        if shape == "discovery" and number in self.holds:
            marks["held_seconds"] = self.args.hold_seconds
            sleep(self.args.hold_seconds)
        if status != 200 or mode == "passthrough":
            self.log(shape=shape, action="passthrough", upstream_status=status, **marks)
            return status, body
        envelope = json.loads(body)
        if mode == "discovery":
            action = self.discovery(envelope, schema, shape, number, user, seen)
            self.log(shape=shape, action=action, upstream_status=status, **marks)
            return 200, json.dumps(envelope, ensure_ascii=False).encode()
        answer = json.loads(envelope["choices"][0]["message"]["content"])
        answer, action = self.tamper(request, shape, answer)
        envelope["choices"][0]["message"]["content"] = json.dumps(answer, ensure_ascii=False)
        self.log(shape=shape, action=action, upstream_status=status, **marks)
        return 200, json.dumps(envelope, ensure_ascii=False).encode()

    def discovery(self, envelope, schema, shape, number, user, seen):
        """The SPEC-017 options; returns the action taken (a code)."""
        args, choice = self.args, envelope["choices"][0]
        if shape == "final" and number == args.length_final:
            choice["message"]["content"] = choice["message"]["content"][:len(choice["message"]["content"]) // 2]
            choice["finish_reason"] = "length"
            return "length_final"
        if shape != "discovery":
            return "unchanged"
        if number == args.length_discovery:
            choice["message"]["content"] = choice["message"]["content"][:len(choice["message"]["content"]) // 2]
            choice["finish_reason"] = "length"
            return "length_discovery"
        first = args.invalid_discovery_from
        by_number = bool(first) and number >= first and (args.invalid_discovery_count == 0
                                                         or number < first + args.invalid_discovery_count)
        by_user = user in args.invalid_user_sha256 and seen <= args.invalid_user_times
        if by_number or by_user:
            answer = json.loads(choice["message"]["content"])
            choice["message"]["content"] = json.dumps(
                invalidate(answer, discovery_family(schema), args.invalid_field), ensure_ascii=False)
            return "invalid_by_number" if by_number else "invalid_by_user"
        return "unchanged"


def serve(args):
    provider = Provider(args)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *ignored):
            pass

        def do_POST(self):
            # The `stream` key is no part of the digest of a recording or of what is forwarded; a streamed request is
            # answered with the stream of the JSON answer this provider built (SPEC-072).
            body, streamed = strip_stream(self.rfile.read(int(self.headers["Content-Length"])))
            try:
                status, payload = provider.handle(body)
            except Drop:
                self.close_connection = True
                return
            except Exception as exc:  # the counts file names the class only
                provider.log(shape="error", action=type(exc).__name__)
                status, payload = 502, b'{"error":"controlled provider failure"}'
            try:
                content_type, payload = reply(streamed, status, payload)
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except OSError:
                pass  # the service gave up on a held request

    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(json.dumps({"base_url": f"http://127.0.0.1:{server.server_port}/v1"}), flush=True)
        server.serve_forever()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", required=True, choices=("unavailable", "duplicate-brief", "duplicate-review", "over-cap-overview",
                                                           "over-cap-chapters", "review-over-cap", "passthrough",
                                                           "discovery", "local-discovery", "unknown-row"))
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--upstream")
    parser.add_argument("--capture-instructions", help="append the system message of final, editorial and review requests")
    parser.add_argument("--upstream-model", help="model name sent upstream in place of the service's own")
    parser.add_argument("--key-env", default="OPENAI_API_KEY")
    parser.add_argument("--tamper-answers", type=int, default=1,
                        help="over-cap modes: tamper the first N final or editorial answers (default 1)")
    parser.add_argument("--cap-brief", type=int, default=4)
    parser.add_argument("--cap-contents", type=int, default=6)
    parser.add_argument("--counts", help="file receiving one JSON line per request (shapes and actions only)")
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--invalid-discovery-from", type=int, default=0)
    parser.add_argument("--invalid-discovery-count", type=int, default=1, help="0 = every later request")
    parser.add_argument("--invalid-user-sha256", action="append", default=[])
    parser.add_argument("--invalid-user-times", type=int, default=1)
    parser.add_argument("--invalid-field")
    parser.add_argument("--length-discovery", type=int, default=0)
    parser.add_argument("--length-final", type=int, default=0)
    parser.add_argument("--drop-requests", default="")
    parser.add_argument("--replay", help="answer from this recording first (the file of replay_provider.py record)")
    parser.add_argument("--unknown-row-from", type=int, default=0, help="unknown-row mode: the first row number N")
    parser.add_argument("--unknown-row-count", type=int, default=1, help="unknown-row mode: rows N .. N + K - 1")
    parser.add_argument("--delay", type=float, default=0)
    parser.add_argument("--hold-discovery", default="", help="discovery request numbers whose answer is held")
    parser.add_argument("--hold-seconds", type=float, default=95)
    args = parser.parse_args(argv)
    if args.mode not in ("unavailable", "local-discovery") and not args.upstream:
        parser.error("this mode forwards to --upstream")
    serve(args)


if __name__ == "__main__":
    sys.exit(main())
