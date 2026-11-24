"""SPEC-013 AC-9 driver: the `describe` request of the shared picture reading, against the real page model.

  check_describe_request.py WORK_DIR [--font TTF --reference-src SRC] [--runs 1]

It draws an invented box-and-arrow picture (a 5x7 bitmap font and the standard library, no font library),
then calls `ModelRoles.from_env().page_reader(digest)` on it through `counting_proxy.py`, which forwards to
the real endpoint and keeps only counts and digests:

  1. `read(1, png, "scan")`, then `read(1, png, "describe")`: the describe request must hold the pinned prompt,
     one image and one data part whose digest equals that of the preceding `scan` answer's text;
  2. `describe` with `use_transcription=False`, and `describe` for an ordinal with no earlier `scan`: no data part;
  3. restricted mode, an unlisted ordinal: `visual_unit_not_authorized`, no request reaches the proxy;
  4. a local stub answering with a missing key, then with a control character: `model_answer_invalid` each;
  5. the same stub, 16 `describe` calls pass and the 17th is `model_budget` (the budget is shared);
  6. a `mixed` request for the T-022 digests; with `--font` and `--reference-src` (a copy of the module's `src/` at T-022's accepted state): the six fixtures of
     AC-8 are read by the built code and by the reference copy against a local recording stub; every request
     body must be byte-identical.

`OPENAI_API_KEY` is read from the environment by the proxy only. Only the invented picture goes to the model.
A `model_unreachable` outcome is repeated up to 3 times. Output is one JSON document of outcomes, counts, digests and a verdict; the exit code is 0 only when every
check is true (a skipped PDF comparison is `pending`, which exits 1); the picture and the answers are never printed.
"""

import argparse
import json
import os
import struct
import subprocess
import sys
import zlib
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from counting_proxy import CountingProxy

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from memory_os import model_roles  # noqa: E402
from memory_os.model_roles import DESCRIBE_PROMPT, ModelError, ModelRoles  # noqa: E402
from memory_os.visual_evidence import DESCRIBE_SCHEMA, read_describe  # noqa: E402

PAGE_MODEL = "gpt-6.1-terra"
UPSTREAM = "https://api.openai.com"
PINS = json.loads((Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "picture_pins.json").read_text())
DESCRIBE_PROMPT_SHA, MIXED_SHA, SCAN_SHA, SYSTEM_SHA = PINS["describe"], PINS["mixed"], PINS["scan"], PINS["system"]

KINDS = ("diagram", "callouts", "chart", "scene", "text")

# --- the picture: boxes, arrows and invented labels, standard library only ---------------------------------

GLYPHS = {
    "A": "01110 10001 10001 11111 10001 10001 10001", "C": "01110 10001 10000 10000 10000 10001 01110",
    "E": "11111 10000 10000 11110 10000 10000 11111", "H": "10001 10001 10001 11111 10001 10001 10001",
    "I": "01110 00100 00100 00100 00100 00100 01110", "K": "10001 10010 10100 11000 10100 10010 10001",
    "N": "10001 11001 10101 10011 10001 10001 10001", "O": "01110 10001 10001 10001 10001 10001 01110",
    "R": "11110 10001 10001 11110 10100 10010 10001", "T": "11111 00100 00100 00100 00100 00100 00100",
    "V": "10001 10001 10001 10001 10001 01010 00100", "W": "10001 10001 10001 10101 10101 11011 10001",
}
W, H, SCALE = 640, 360, 4


def picture():
    px = bytearray(b"\xff" * (W * H))

    def put(x, y, v=0):
        if 0 <= x < W and 0 <= y < H:
            px[y * W + x] = v

    def block(x0, y0, x1, y1, v=0):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                put(x, y, v)

    def box(x0, y0, x1, y1):
        block(x0, y0, x1, y0 + 2); block(x0, y1 - 2, x1, y1)
        block(x0, y0, x0 + 2, y1); block(x1 - 2, y0, x1, y1)

    def line(x0, y0, x1, y1):
        n = max(abs(x1 - x0), abs(y1 - y0), 1)
        for i in range(n + 1):
            x, y = round(x0 + (x1 - x0) * i / n), round(y0 + (y1 - y0) * i / n)
            block(x - 1, y - 1, x + 1, y + 1)

    def arrow(x0, y0, x1, y1):
        line(x0, y0, x1, y1)
        dx, dy = x1 - x0, y1 - y0
        n = max((dx * dx + dy * dy) ** 0.5, 1)
        ux, uy = dx / n, dy / n
        for s in range(14):
            for k in range(-int(s * 0.55), int(s * 0.55) + 1):
                put(round(x1 - ux * s - uy * k), round(y1 - uy * s + ux * k))

    def label(text, x, y):
        for i, ch in enumerate(text):
            for r, row in enumerate(GLYPHS[ch].split()):
                for c, bit in enumerate(row):
                    if bit == "1":
                        block(x + (i * 6 + c) * SCALE, y + r * SCALE, x + (i * 6 + c) * SCALE + SCALE - 1,
                              y + r * SCALE + SCALE - 1)

    for text, x0, y0 in (("INTAKE", 20, 40), ("CHECK", 240, 40), ("ARCHIVE", 440, 40), ("REVIEW", 240, 240)):
        box(x0, y0, x0 + 180, y0 + 60)
        label(text, x0 + 90 - (len(text) * 6 - 1) * SCALE // 2, y0 + 16)
    arrow(202, 70, 238, 70)
    arrow(422, 70, 438, 70)
    arrow(330, 102, 330, 238)
    label("OK", 440, 150)
    label("NO", 345, 160)
    arrow(440, 140, 440, 105)
    rows = b"".join(b"\x00" + bytes(px[y * W:(y + 1) * W]) for y in range(H))

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


# --- a local stand-in endpoint --------------------------------------------------------------------------------

class Stub:
    """A loopback chat endpoint: records the digest of each body and answers with `answer(n)`."""

    def __init__(self, answer):
        stub = self
        self.bodies, self.answer = [], answer

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                stub.bodies.append(sha256(raw).hexdigest())
                reply = json.dumps({"choices": [{"finish_reason": "stop", "message": {
                    "content": json.dumps(stub.answer(len(stub.bodies)))}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


VALID = {"kind": "scene", "summary": "x", "prose": "x", "nodes": [], "edges": [], "callouts": [],
         "chart": {"unit": "", "categories": [], "series": []}}


def roles_for(url, **extra):
    env = {"MEMORY_OS_PAGE_MODEL": PAGE_MODEL, "MEMORY_OS_PAGE_ENDPOINT": url}
    roles = ModelRoles.from_env(env)
    return ModelRoles(page_role=roles.page_role, **extra) if extra else roles


def refusal(call):
    try:
        call()
    except ModelError as error:
        return error.args[0]
    return "no_refusal"


def trace(events):
    return lambda importance, block, **details: events.append(
        f"[IMP:{importance}][{details['function']}][{block}] " + " ".join(
            f"{k}={v}" for k, v in details.items() if k != "function"))


def attempt(call):
    """Repeat a real call up to 3 times when it ends `model_unreachable`."""
    for tries in range(1, 4):
        try:
            return call(), tries
        except ModelError as error:
            if error.args[0] != "model_unreachable" or tries == 3:
                return error.args[0], tries


# --- the checks -------------------------------------------------------------------------------------------------

def real_run(png, digest):
    results = {}
    with CountingProxy(UPSTREAM) as proxy:
        read = roles_for(f"http://127.0.0.1:{proxy.port}/v1").page_reader(digest)
        events = []
        proxy.label = "scan"
        scan, tries = attempt(lambda: read(1, png, "scan"))
        results["scan"] = {"outcome": "ok" if isinstance(scan, dict) else scan, "tries": tries}
        proxy.label = "describe"
        answer, tries = attempt(lambda: read_describe(read, 1, png, trace(events)))
        ok = isinstance(answer, dict)
        results["describe"] = {"outcome": "ok" if ok else answer, "tries": tries,
                               "has_every_key": ok and set(answer) == set(DESCRIBE_SCHEMA["properties"]),
                               "kind": answer["kind"] if ok else None, "kind_in_closed_list": ok and answer["kind"] in KINDS,
                               "nodes": len(answer["nodes"]) if ok else None, "edges": len(answer["edges"]) if ok else None}
        proxy.label = "withheld"
        withheld, tries = attempt(lambda: read_describe(read, 1, png, trace(events), use_transcription=False))
        results["withheld"] = {"outcome": "ok" if isinstance(withheld, dict) else withheld, "tries": tries}
        proxy.label = "mixed"
        mixed, tries = attempt(lambda: read(3, png, "mixed"))
        results["mixed"] = {"outcome": "ok" if isinstance(mixed, dict) else mixed, "tries": tries}
        proxy.label = "no_scan"
        no_scan, tries = attempt(lambda: read_describe(read, 2, png, trace(events)))
        results["no_scan"] = {"outcome": "ok" if isinstance(no_scan, dict) else no_scan, "tries": tries}
        scan_digests = [r.get("scan_text_sha256") for r in proxy.take("scan") if r.get("status") == 200]
        facts = {}
        for label in ("scan", "describe", "withheld", "mixed", "no_scan"):
            facts[label] = [{k: r.get(k) for k in ("mode", "status", "images", "data_parts", "data_sha256",
                                                    "user_text_base_sha256", "language_sentence", "system_sha256",
                                                    "model")} for r in proxy.take(label)]
        request = facts["describe"][-1] if facts["describe"] else {}
        results["checks"] = {
            "describe_prompt_digest": request.get("user_text_base_sha256"),
            "describe_has_one_image_one_data_part": (request.get("images"), request.get("data_parts")) == (1, 1),
            "data_part_digest_equals_scan_answer_digest": bool(scan_digests) and request.get("data_sha256") == scan_digests[-1],
            "reader_digest_equals_scan_answer_digest": bool(scan_digests) and read.transcription_digest(1) == scan_digests[-1],
            "withheld_has_no_data_part": [r["data_parts"] for r in facts["withheld"]] == [0] * len(facts["withheld"]) != [],
            "no_scan_has_no_data_part": [r["data_parts"] for r in facts["no_scan"]] == [0] * len(facts["no_scan"]) != [],
            # A repeated `model_unreachable` leaves more than one record per label: compare the set of digests.
            "scan_user_text_equals_t022": {r["user_text_base_sha256"] for r in facts["scan"]} == {SCAN_SHA},
            "mixed_user_text_equals_t022": {r["user_text_base_sha256"] for r in facts["mixed"]} == {MIXED_SHA},
            "system_text_equals_t022_in_every_request": {r["system_sha256"] for label in facts for r in facts[label]} == {SYSTEM_SHA},
            "describe_prompt_equals_pinned_digest": request.get("user_text_base_sha256") == DESCRIBE_PROMPT_SHA
            and sha256(DESCRIBE_PROMPT.encode()).hexdigest() == DESCRIBE_PROMPT_SHA,
            # Judged on the last attempt of each label: an earlier `model_unreachable` is repeated, not counted.
            "last_attempt_of_each_label_status_200": all(facts[label] and facts[label][-1]["status"] == 200
                                                         for label in facts),
            "requests_total": len(proxy.records),
        }
        results["proxy"] = facts
        results["trace"] = events
    return results


def restricted_run(png, digest):
    with CountingProxy(UPSTREAM) as proxy:
        restricted = roles_for(f"http://127.0.0.1:{proxy.port}/v1", allowed_digest=digest,
                               allowed_pages=frozenset({1}), allowed_model=PAGE_MODEL)
        read = restricted.page_reader(digest, unit="picture")
        events = []
        reason = refusal(lambda: read_describe(read, 2, png, trace(events)))
        return {"outcome": reason, "requests_reaching_transport": len(proxy.records), "trace": events}


def stub_runs(png, digest):
    out = {}
    bad = {"missing_key": {k: v for k, v in VALID.items() if k != "chart"},
           "control_character": {**VALID, "summary": "a\x07b"}}
    for name, answer in bad.items():
        stub = Stub(lambda n, answer=answer: answer)
        try:
            out[name] = {"outcome": refusal(lambda: roles_for(stub.url).page_reader(digest)(1, png, "describe")),
                         "requests": len(stub.bodies)}
        finally:
            stub.close()
    stub = Stub(lambda n: VALID)
    try:
        read = roles_for(stub.url).page_reader(digest)
        passed = sum(isinstance(read(1, png, "describe"), dict) for _ in range(model_roles.PAGE_CALLS))
        out["budget"] = {"calls_that_passed": passed, "next_outcome": refusal(lambda: read(1, png, "describe")),
                         "requests": len(stub.bodies)}
    finally:
        stub.close()
    return out


PDF_SCRIPT = """
import sys
from hashlib import sha256
from memory_os.model_roles import ModelRoles
from memory_os.reader import read_host_pdf
data = open(sys.argv[1], "rb").read()
d = sha256(data).hexdigest()
roles = ModelRoles.from_env()
r = read_host_pdf(sys.argv[1], d, page_reader=roles.page_reader(d))
print(r.reason, r.pages)
"""


def pdf_comparison(work, font, reference_src):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from t022_fixtures import Font, cases
    out = {}
    for variant, source in (("built", None), ("reference", reference_src)):
        out[variant] = {}
        for name, pdf in cases(Font(font)).items():
            path = work / f"{name}.pdf"
            path.write_bytes(pdf)
            stub = Stub(lambda n: {"text": "fictional", "claims": [], "credits": []})
            env = {k: v for k, v in os.environ.items() if not k.startswith("MEMORY_OS_") and k not in ("OPENAI_API_KEY", "PYTHONPATH")}
            env.update(MEMORY_OS_PAGE_MODEL=PAGE_MODEL, MEMORY_OS_PAGE_ENDPOINT=stub.url, PYTHONDONTWRITEBYTECODE="1")
            if source:
                env["PYTHONPATH"] = str(source)
            done = subprocess.run([sys.executable, "-B", "-c", PDF_SCRIPT, str(path)], env=env, capture_output=True,
                                  text=True, timeout=300)
            stub.close()
            out[variant][name] = {"exit": done.returncode, "bodies": stub.bodies}
    names = out["built"].keys()
    return {"cases": {n: {"requests": len(out["built"][n]["bodies"]),
                          "byte_identical": out["built"][n]["bodies"] == out["reference"][n]["bodies"]
                          and out["built"][n]["exit"] == out["reference"][n]["exit"] == 0
                          and bool(out["built"][n]["bodies"])} for n in names}}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work", type=Path)
    parser.add_argument("--font", type=Path)
    parser.add_argument("--reference-src", type=Path)
    args = parser.parse_args()
    assert os.environ.get("OPENAI_API_KEY"), "OPENAI_API_KEY must be in the environment"
    args.work.mkdir(parents=True)
    png = picture()
    (args.work / "invented-diagram.png").write_bytes(png)
    digest = sha256(png).hexdigest()
    report = {"picture": {"bytes": len(png), "sha256": digest},
              "prompt_sha256": sha256(DESCRIBE_PROMPT.encode()).hexdigest(),
              "real": real_run(png, digest), "unlisted_ordinal": restricted_run(png, digest), "stubs": stub_runs(png, digest)}
    if args.font and args.reference_src:
        report["pdf_against_reference"] = pdf_comparison(args.work, args.font, args.reference_src)
    else:
        report["pdf_against_reference"] = "pending: pass --font and --reference-src"
    real, stubs = report["real"], report["stubs"]
    checks = {f"real.{k}": v for k, v in real["checks"].items() if type(v) is bool}
    checks.update({
        "real.scan_ok": real["scan"]["outcome"] == "ok", "real.describe_ok": real["describe"]["outcome"] == "ok",
        "real.describe_has_every_key": real["describe"]["has_every_key"],
        "real.describe_kind_in_closed_list": real["describe"]["kind_in_closed_list"],
        "real.withheld_ok": real["withheld"]["outcome"] == "ok", "real.no_scan_ok": real["no_scan"]["outcome"] == "ok",
        "real.mixed_ok": real["mixed"]["outcome"] == "ok",
        "unlisted.refused_visual_unit_not_authorized": report["unlisted_ordinal"]["outcome"] == "visual_unit_not_authorized",
        "unlisted.no_request_reached_transport": report["unlisted_ordinal"]["requests_reaching_transport"] == 0,
        "stub.missing_key_refused": stubs["missing_key"]["outcome"] == "model_answer_invalid",
        "stub.control_character_refused": stubs["control_character"]["outcome"] == "model_answer_invalid",
        "stub.budget_16_then_refused": (stubs["budget"]["calls_that_passed"], stubs["budget"]["next_outcome"],
                                        stubs["budget"]["requests"]) == (16, "model_budget", 16)})
    comparison = report["pdf_against_reference"]
    if isinstance(comparison, dict):
        checks.update({f"pdf.{name}.byte_identical": case["byte_identical"] for name, case in comparison["cases"].items()})
    else:
        checks["pdf.byte_identical_to_t022_reference"] = "pending"
    report["checks"] = checks
    report["verdict"] = ("pass" if all(v is True for v in checks.values())
                         else "pending" if all(v in (True, "pending") for v in checks.values()) else "fail")
    print(json.dumps(report, indent=1))
    sys.exit(0 if report["verdict"] == "pass" else 1)


if __name__ == "__main__":
    main()
