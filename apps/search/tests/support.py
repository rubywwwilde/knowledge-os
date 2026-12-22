"""Helpers of the tests: invented notes, the pipeline's golden fixtures, a running `serve`, the cutting invariants."""

from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
PIPELINE = APP.parent / "mdfy-pipeline"
FIXTURES = PIPELINE / "tests" / "fixtures"
TOKEN = "k" * 40
COMMAND = [str(APP / ".venv" / "bin" / "kos-search")]


def content_id(seed: str) -> str:
    return "sha256:" + hashlib.sha256(seed.encode()).hexdigest()


def note_id(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def plain_note(kind: str, body: str, **header) -> bytes:
    lines = [f"kind: {kind}"] + [f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in header.items()]
    return ("---\n" + "\n".join(lines) + "\n---\n\n" + body).encode()


# -- an invented models file for a stub provider on loopback ----------------------------------------------------------


def stub_models(directory: Path, stub_url: str, key_path, key_name: str, *, embed: bool = True, rerank: bool = True,
                embed_model: str = "qwen/qwen3-embedding-8b", rerank_model: str = "qwen/qwen3-reranker-8b",
                embed_request: dict | None = None, rerank_request: dict | None = None, name: str = "models.toml",
                layer: str = "synthetic", provider: str = "openrouter", rule: bool = True,
                rule_layer: str | None = None, answer: bool = False, answer_model: str = "deepseek/deepseek-v4.1-flash",
                answer_request: dict | None = None, answer_caps: dict | None = None, answer_rule: bool = True,
                provider_extra: dict | None = None) -> dict:
    """Write an invented `models.toml` (mode 600) whose jobs run on a loopback stub declared as a forwarding proxy of an
    invented HTTPS provider, with the key by reference to `key_path`; returns the environment that names it."""
    def value(item) -> str:
        if isinstance(item, dict):
            return "{ " + ", ".join(f"{key} = {value(inner)}" for key, inner in item.items()) + " }" if item else "{}"
        if isinstance(item, list):
            return "[" + ", ".join(value(inner) for inner in item) + "]"
        return "true" if item is True else "false" if item is False else json.dumps(item)

    def table(request: dict | None) -> str:
        return "".join(f"{key} = {value(inner)}\n" for key, inner in (request or {}).items())

    protocols = '["chat-completions", "embeddings", "rerank"]' if answer else '["embeddings", "rerank"]'
    lines = ["version = 1", "[instance]", f'layer = "{layer}"',
             "[providers.upstream]", f"protocol = {protocols}", 'locality = "cloud"',
             'base_url = "https://upstream.invalid/api/v1"',
             f"[providers.{provider}]", f"protocol = {protocols}", 'locality = "cloud"',
             f"base_url = {json.dumps(stub_url)}", 'forwards_to = "upstream"',
             f"key = {{ file = {json.dumps(str(key_path))}, var = {json.dumps(key_name)} }}",
             *[f"{key} = {json.dumps(item)}" for key, item in (provider_extra or {}).items()]]
    for role, wanted, model, request in (("embed", embed, embed_model, embed_request), ("rerank", rerank, rerank_model, rerank_request)):
        if wanted:
            lines += [f"[jobs.{role}]", f'use = [{json.dumps(provider + ":" + model)}]']
            if request:
                lines += [f"[jobs.{role}.request]", table(request).rstrip("\n")]
    if answer:
        lines += ["[jobs.answer]", f'use = [{json.dumps(provider + ":" + answer_model)}]']
        lines += [f"{key} = {value(inner)}" for key, inner in (answer_caps or {}).items()]
        if answer_request:
            lines += ["[jobs.answer.request]", table(answer_request).rstrip("\n")]
        if answer_rule:
            lines += ["[[egress]]", 'to = "upstream"', f'layers = ["{rule_layer or layer}"]',
                      'material = ["text", "transcripts", "queries"]', f'models = [{json.dumps(answer_model)}]', 'sources = "all"']
            if (rule_layer or layer) == "owner":
                lines += ['recorded = "an invented note"']
    if rule:
        rule_layer = rule_layer or layer
        lines += ["[[egress]]", 'to = "upstream"', f'layers = ["{rule_layer}"]', 'material = ["text", "transcripts", "queries"]',
                  'sources = "all"']
        if rule_layer == "owner":      # the owner layer needs the rule to name its models and say where the consent is recorded
            lines += [f'models = [{json.dumps(embed_model)}, {json.dumps(rerank_model)}]', 'recorded = "an invented note"']
    path = directory / name
    path.write_text("\n".join(lines) + "\n")
    path.chmod(0o600)
    return {"KOS_MODELS_CONFIG": str(path)}


# -- invented base notes in the layout of the pipeline's converters ------------------------------------------------


def table(letters: list[str], first: int, count: int, tag: str) -> str:
    head = "| # | " + " | ".join(letters) + " |\n| --- | " + " | ".join("---" for _ in letters) + " |"
    rows = [f"| {first + k} | " + " | ".join(f"{tag}{first + k}{letter.lower()}" for letter in letters) + " |" for k in range(count)]
    return "\n".join([head, *rows])


def base_xlsx() -> bytes:
    wide = [f"A{chr(65 + k)}" for k in range(8)]
    body = "\n".join([
        "<!--mdfy-xlsx-0-intro-->",
        "## Sheet 1 · Berths <a id=\"mdfy-xlsx-0-s1\"></a>",
        "",
        "**Shape** · 80 rows",
        "",
        "<!--mdfy-xlsx-0-rows-1-->",
        table(["A", "B", "C"], 1, 80, "alder"),
        "<!--mdfy-xlsx-0-rows-1-end-->",
        "",
        "**A12** · a long cell with a \\* star and a mark\\.",
        "",
        "## Sheet 2 · Wide group <a id=\"mdfy-xlsx-0-s2\"></a>",
        "",
        "**Columns A–H**",
        "",
        table(["A", "B", "C", "D", "E", "F", "G", "H"], 1, 5, "wide"),
        "",
        "**Columns AA–AH**",
        "",
        table(wide, 1, 5, "wider"),
        "",
    ])
    return plain_note("xlsx", body + "\n", sha256="a" * 64)


def base_csv() -> bytes:
    return plain_note("csv", table(["A", "B", "C", "D"], 1, 220, "dock") + "\n", sha256="b" * 64)


def base_pptx() -> bytes:
    body = ("Opening line before any slide\n\n## Slide 1 · Intro <a id=\"mdfy-pptx-0-s1\"></a>\n\nFirst slide text about cranes.\n\n"
            "## Slide 2 <a id=\"mdfy-pptx-0-s2\"></a>\n\n" + "\n\n".join(f"Paragraph {k} about quay lights. " * 12 for k in range(6)) +
            "\n\n## Slide 3 (hidden) · Last <a id=\"mdfy-pptx-0-s3\"></a>\n\nLast slide.\n")
    return plain_note("pptx", body, sha256="c" * 64)


def base_markdown() -> bytes:
    body = ("Intro text before headings.\n\n# Harbour\n\nAbout the harbour.\n\n## Piers\n\nPier text.\n\n```\n# not a heading\n```\n\n"
            "## Cranes\n\n" + ("Crane paragraph with words. " * 40 + "\n\n") * 4 + "# Closing\n\nThe end.\n")
    return plain_note("text", body, sha256="d" * 64)


def speech_base_note(texts: list[str], gap_ms: int = 20_000) -> bytes:
    """A base speech note: its segments start `gap_ms` apart; built with the pipeline's own reader's rules."""
    from kos_search import readers

    entity = readers.load("speech").entity_encode
    stamp = readers.load("speech").stamp_ms
    timeline, byte = [], 0
    for n, text in enumerate(texts):
        data = text.encode()
        timeline.append(f"s{n + 1} {n * gap_ms} {n * gap_ms + 4000} {byte} {byte + len(data)}")
        byte += len(data) + 1
    duration = len(texts) * gap_ms
    transcript = "\n".join(texts).encode()
    rows = [f'- <a id="speech-s{n}"></a>[{stamp(n0 * gap_ms)}](#speech-s{n}) {entity(text)}'
            for n, (n0, text) in enumerate(zip(range(len(texts)), texts), 1)]
    first = {}
    for n in range(len(texts)):
        first.setdefault((n * gap_ms) // 300000, n + 1)
    contents = [f"- [{stamp(bucket * 300000)}](#speech-s{n})" for bucket, n in sorted(first.items())]
    timeline_hash = hashlib.sha256(("".join(r + "\n" for r in timeline) + f"{duration} 1\n").encode()).hexdigest()
    header = "\n".join(["kind: media", "media_type: audio/ogg", "sha256: " + "e" * 64, "size_bytes: 10", "converter: whisper",
                        "media_kind: audio", "container: ogg", "audio_stream: 1", f"duration_ms: {duration}",
                        "speech_timeline_version: 1", f"transcript_sha256: {hashlib.sha256(transcript).hexdigest()}",
                        f"timeline_sha256: {timeline_hash}"])
    body = "\n".join(["## Time Contents", "", *contents, "", "## Transcript", "", *rows, "", "<!-- mdfy-speech-timeline-v1",
                      *timeline, "-->", ""])
    return f"---\n{header}\n---\n\n{body}".encode()


# -- the cutting invariants (SPEC-063 AC-8), written apart from the cutting -------------------------------------------

MARKUP = re.compile(r'<a id="[^"]*"></a>|<!--/?mdfy.*?-->')
BACKSLASH = re.compile(r"\\([!-/:-@\[-`{-~])")


def collapse(text: str) -> str:
    return " ".join(text.split())


def check_units(raw: bytes, cut, regions: list[tuple[int, int]] | None = None, speech_texts: list[str] | None = None) -> None:
    units = cut.units
    assert len({u.unit_id for u in units}) == len(units), "unit IDs repeat"
    previous_end = -1
    for unit in units:
        assert unit.note_start >= previous_end, f"units overlap at {unit.unit_id}"
        assert unit.note_start < unit.note_end
        assert len(unit.text) <= 2000, unit.unit_id
        previous_end = unit.note_end
        if unit.decoding != "entities":
            sliced = MARKUP.sub("", raw[unit.note_start:unit.note_end].decode())
            if unit.decoding == "backslash":
                sliced = BACKSLASH.sub(r"\1", sliced)
            assert collapse(sliced) == collapse(unit.text), unit.unit_id
    if regions:
        for start, end in regions:
            position = start
            for unit in units:
                if unit.note_end <= start or unit.note_start >= end:
                    continue
                gap = raw[position:max(position, unit.note_start)].decode()
                assert not collapse(MARKUP.sub("", gap)), f"bytes not in a unit before {unit.unit_id}: {gap[:40]!r}"
                position = max(position, unit.note_end)
            tail = raw[position:end].decode()
            assert not collapse(MARKUP.sub("", tail)), f"bytes not in a unit at the end: {tail[:40]!r}"
    if speech_texts is not None:
        for unit in units:
            assert unit.text == " ".join(speech_texts[unit.segment_first - 1:unit.segment_last]) or unit.family == "speech" and len(
                unit.text) < len(speech_texts[unit.segment_first - 1])


def body_region(raw: bytes) -> tuple[int, int]:
    return raw.index(b"\n---\n\n") + 6, len(raw)


def compact_regions(raw: bytes) -> list[tuple[int, int]]:
    text = raw.decode()
    regions = []
    for match in re.finditer(r'<!--(mdfy-v3-\d+-)open-f(\d+)--><a id="[^"]*"></a>\n', text):
        close = text.index(f"<!--{match[1]}close-f{match[2]}-->", match.end())
        regions.append((len(text[:match.end()].encode()), len(text[:close].encode())))
    return regions


# -- a running child --------------------------------------------------------------------------------------------


class Child:
    def __init__(self, index_dir: Path, model: str | None = None, extra_env: dict | None = None, token: str | None = TOKEN) -> None:
        self.dir = index_dir
        env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/"), "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
               "HF_HUB_DISABLE_TELEMETRY": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        if token:
            env["KOS_SEARCH_TOKEN"] = token
        if model:
            env["SEARCH_EMBEDDING_MODEL"] = model
        env["KOS_SEARCH_EXIT_WITH_HOST"] = "1"      # the server ends when this process is gone, even killed (no teardown runs)
        env.update(extra_env or {})
        self.err = tempfile.NamedTemporaryFile(prefix="kos-search-err", delete=False)
        # stdin is a pipe the test process alone holds the write end of (not inheritable by its other children): its close,
        # by exit or by SIGKILL, is the server's request to stop.
        self.process = subprocess.Popen([*COMMAND, "serve", "--index", str(index_dir), "--port", "0"], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=self.err, env=env, text=True)
        self.ready = None
        self.url = None

    def wait_ready(self) -> dict:
        line = self.process.stdout.readline()
        self.ready = json.loads(line)
        self.url = self.ready["url"]
        return self.ready

    def call(self, method: str, path: str, body=None, token: str | None = TOKEN, op: str | None = None, raw_body: bytes | None = None):
        data = raw_body if raw_body is not None else (None if body is None else json.dumps(body).encode())
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if op:
            headers["X-Operation-Id"] = op
        request = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def put_note(self, cid: str, raw: bytes, epoch: int = 1):
        return self.call("PUT", f"/v1/notes/{cid}", {"note_content_id": note_id(raw), "epoch": epoch, "markdown": raw.decode()})

    def holders(self, mapping: dict[str, list[str]]):
        return self.call("PUT", "/v1/holders", {"contents": [{"content_id": c, "file_ids": f} for c, f in mapping.items()]})

    def search(self, query: str, **body):
        payload = {"query": query, "limit": 8, "units_per_note": 3, "versions": "all", "filters": {}, **body}
        status, answer = self.call("POST", "/v1/search", payload)
        assert status == 200, answer
        return answer

    def stop(self) -> int:
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
        code = self.process.wait(30)
        self.process.stdin.close()
        self.err.close()
        return code

    def stderr(self) -> str:
        return Path(self.err.name).read_text()

    def wait_vectors(self, timeout: float = 240) -> dict:
        end = time.time() + timeout
        while time.time() < end:
            _, status = self.call("GET", "/v1/status")
            if status["vectors"]["state"] == "failed" or (status["vectors"]["state"] == "ready" and status["index"]["pending_vectors"] == 0):
                return status
            time.sleep(0.5)
        raise AssertionError("vectors not ready")


def model_path() -> str | None:
    return os.environ.get("SEARCH_EMBEDDING_MODEL") or None
