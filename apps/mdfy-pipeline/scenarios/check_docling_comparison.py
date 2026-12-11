"""Drive the fictional SPEC-080 corpus through isolated loopback services.

Run with the module's Python and a new evidence directory. Each fixture/arm has
one instance and two epochs. See --help for optional parsers and page roles.

manifest.json freezes the sources. run.json records configuration, attempts and
format verdicts. Each attempt keeps its HTTP reply, ordered changes, SQLite
receipt, conversion log, CONVERSION.md, SOURCE, optional CHUNKS and item map,
copied relative assets, and downstream evidence in its own work directory.
The consumer and validator each get SOURCE, OUT, WORK, and (when applicable)
CHUNKS through the environment. They can write egress.json in their respective
working directories and the consumer can write WORK/segmentation.json with an
integer calls count including retries. The validator writes the JSON verdict
described by --validator. No shell is used.
"""

import argparse
import base64
from contextlib import closing, contextmanager
from hashlib import sha256
from html.parser import HTMLParser
import http.client
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import tomllib
from threading import Event, Thread
from time import monotonic, sleep
from urllib.parse import unquote, unquote_to_bytes, urlsplit
from uuid import UUID, uuid4
from zipfile import ZipFile

from markdown_it import MarkdownIt
from yaml import YAMLError

from memory_os.notes import split_note
from service_env import clean_environment


ROOT = Path(__file__).resolve().parents[1]
ARMS = ("reference", "candidate")
ATTEMPTS = ("cold", "warm")
STRUCTURED = {"pdf", "docx", "pptx", "xlsx", "html"}
PAGE_ENV = {
    "MEMORY_OS_PAGE_ENDPOINT", "MEMORY_OS_PAGE_MODEL", "OPENAI_API_KEY", "OPENROUTER_API_KEY",
    "KOS_MODELS_CONFIG",
    "MEMORY_OS_RESTRICT_MODEL_ACCESS", "MEMORY_OS_ALLOWED_SHA256", "MEMORY_OS_ALLOWED_PAGES",
    "MEMORY_OS_ALLOWED_MODEL",
    "MEMORY_OS_VISUAL_LANGUAGE",
}
MARKDOWN = MarkdownIt("commonmark", {"html": True}).enable("table")
RESERVED = re.compile(r"<!--\s*/?mdfy-v3-|\]\(#mdfy-v3-", re.IGNORECASE)
MARKDOWN_ESCAPES = re.compile(r"\\([!\"#$%&'()*+,./:;<=>?@\[\]\\^_`{|}~-])")
OUT_MARKER = re.compile(
    rb'(?m)^<!--mdfy-v3-(?P<note>\d+)-(?P<mode>open|close)-f(?P<id>\d+)-->'
    rb'(?:<a id="mdfy-v3-(?P=note)-f(?P=id)"></a>)?\r?\n'
)


class ComparisonError(Exception):
    """A bounded reason belonging in a receipt."""


def digest(data):
    return sha256(data).hexdigest()


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def read_json(path):
    return json.loads(path.read_bytes())


def outcome(status, reason=None, **facts):
    return {"status": status, **({"reason": reason} if reason else {}), **facts}


def require(condition, reason):
    if not condition:
        raise ComparisonError(reason)


def ms(started):
    return round((monotonic() - started) * 1000)


def markdown_body(data, expected_header):
    header, body = split_note(data.decode("utf-8"))
    require(header == expected_header, "conversion_envelope_header_mismatch")
    return body.encode("utf-8")


def fingerprint(path):
    """Fingerprint the pinned local files without putting their contents in evidence."""
    if path is None or not path.exists():
        return None
    if path.is_file():
        with path.open("rb") as stream:
            from hashlib import file_digest
            return file_digest(stream, "sha256").hexdigest()
    files = [(str(item.relative_to(path)), fingerprint(item)) for item in sorted(path.rglob("*")) if item.is_file()]
    return digest(json.dumps(files, ensure_ascii=False).encode("utf-8"))


def module_fingerprint():
    files = [(str(path.relative_to(ROOT)), fingerprint(path)) for path in sorted((ROOT / "src").rglob("*.py"))]
    return digest(json.dumps(files, ensure_ascii=False).encode("utf-8"))


def stop_process(process):
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=6)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=6)
        except ProcessLookupError:
            process.wait(timeout=6)


class RssSampler:
    """Sample all participating process trees together at a fixed interval."""

    def __init__(self, root_pid, interval):
        self.roots = {root_pid}
        self.interval = interval
        self.stage = "conversion"
        self.peaks = {}
        self.samples = 0
        self.failures = 0
        self.descendants = set()
        self.stopped = Event()
        self.thread = Thread(target=self.sample, name="comparison-rss", daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stopped.set()
        self.thread.join()

    def sample(self):
        while not self.stopped.is_set():
            stage = self.stage
            try:
                process = subprocess.run(["ps", "-axo", "pid=,ppid=,rss="], capture_output=True,
                                         text=True, timeout=4, check=True)
                rows = [tuple(map(int, line.split())) for line in process.stdout.splitlines()]
                selected = set(self.roots)
                while True:
                    added = {pid for pid, parent, _ in rows if parent in selected}
                    if added <= selected:
                        break
                    selected.update(added)
                self.descendants.update(selected - set(self.roots))
                total = sum(rss for pid, _, rss in rows if pid in selected) * 1024
                self.peaks[stage] = max(self.peaks.get(stage, 0), total)
                self.samples += 1
            except (OSError, ValueError, subprocess.SubprocessError):
                self.failures += 1
            self.stopped.wait(self.interval)

    def report(self):
        return {"interval_ms": round(self.interval * 1000), "samples": self.samples,
                "failed_samples": self.failures, "peak_combined_rss_bytes": max(self.peaks.values(), default=None),
                "stage_peak_combined_rss_bytes": self.peaks, "observed_descendant_pids": sorted(self.descendants)}


class Service:
    def __init__(self, process, port, token, startup_ms):
        self.process = process
        self.port = port
        self.token = token
        self.startup_ms = startup_ms

    def call(self, method, route, data=None):
        headers = {"Authorization": f"Bearer {self.token}"}
        if method == "GET":
            headers["X-Log"] = "failures"
        if data is not None:
            headers["Content-Type"] = "application/json"
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)) as connection:
            connection.request(method, route, json.dumps(data) if data is not None else None, headers)
            response = connection.getresponse()
            body = json.loads(response.read())
            operation = body["operation"]
            require(UUID(operation).version == 7 and response.getheader("X-Operation-Id") == operation,
                    "http_operation_unbound")
            if response.status != 200:
                code = body.get("errors", [{}])[0].get("code", "unknown")
                raise ComparisonError(f"http_{response.status}_{code}")
            return body

    def final(self, sha, previous, timeout):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            require(self.process.poll() is None, "service_exited_during_conversion")
            body = self.call("GET", f"/v1/notes/{sha}?wait_seconds=1")
            if body["final"] and (previous is None or body["epoch"] > previous):
                return body
        raise ComparisonError("conversion_wait_timeout")

    def changes(self, sha):
        rows, cursor = [], 0
        while True:
            page = self.call("GET", f"/v1/changes?after_event={cursor}&limit=200&item={sha}")
            rows.extend(page["items"])
            if not page["more_items"]:
                return rows
            require(page["next_event"] > cursor, "changes_feed_cursor_stalled")
            cursor = page["next_event"]


@contextmanager
def service(directory, environment, *, replay=False):
    instance = directory / "instance"
    if not replay:
        instance.mkdir()
    token = secrets.token_hex(32)
    environment = clean_environment({}, **{**environment, "MEMORY_OS_DOOR_TOKEN": token})
    name = "service-replay" if replay else "service"
    ready_path = directory / f"{name}.stdout"
    log_path = directory / f"{name}.log"
    started = monotonic()
    with ready_path.open("wb") as stdout, log_path.open("wb") as stderr:
        process = subprocess.Popen([sys.executable, "-B", "-m", "memory_os.cli", "serve",
                                    "--instance", str(instance)], cwd=ROOT, env=environment,
                                   stdout=stdout, stderr=stderr, start_new_session=True)
        try:
            deadline = monotonic() + 20
            while monotonic() < deadline:
                first = ready_path.read_bytes().partition(b"\n")
                if first[1]:
                    ready = json.loads(first[0])
                    url = urlsplit(ready["url"])
                    require(ready["ready"] is True and ready["pid"] == process.pid
                            and url.scheme == "http" and url.hostname == "127.0.0.1" and url.port,
                            "invalid_service_ready_receipt")
                    yield Service(process, url.port, token, ms(started))
                    return
                require(process.poll() is None, "service_start_exited")
                sleep(0.05)
            raise ComparisonError("service_start_timeout")
        finally:
            stop_process(process)


def independent_commit(instance, snapshot, events, previous):
    sha, epoch, item = (snapshot[key] for key in ("sha256", "epoch", "item_id"))
    if previous is not None:
        restarts = [event for event in events if event["change"] == "started_again" and event["seq"] == epoch]
        require(epoch > previous["epoch"] and len(restarts) == 1, "new_epoch_not_committed")
    else:
        require(epoch == 0, "initial_epoch_not_zero")
    changes = [event for event in events if event.get("epoch") == epoch and event["item_id"] == item]
    starts = [event for event in changes if event["change"] == "step_started" and event["step"] == "convert"]
    ends = [event for event in changes if event["change"] == "step_finished" and event["step"] == "convert"]
    require(len(starts) == 1 and len(ends) == 1 and starts[0]["unit"] == ends[0]["unit"]
            and starts[0]["seq"] < ends[0]["seq"], "conversion_unit_not_correlated")
    unit = ends[0]["unit"]
    UUID(unit)
    require((previous or {}).get("unit") != unit, "conversion_unit_reused")
    note = snapshot["note"]
    with closing(sqlite3.connect((instance / "door.sqlite3").as_uri() + "?mode=ro", uri=True, timeout=4)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT epoch, convert, describe, note, note_sha256, note_bytes FROM items "
                         "WHERE item_id = ? AND sha256 = ?", (item, sha)).fetchone()
    require(row is not None and row["epoch"] == epoch
            and row["convert"] == ends[0]["outcome"] == snapshot["stages"]["convert"]["state"],
            "independent_conversion_status_mismatch")
    require(snapshot["models"]["text"] is False and row["describe"] in (None, "skipped")
            and snapshot["stages"]["describe"]["state"] == "skipped", "in_service_description_was_enabled")
    receipt = {"epoch": epoch, "item_id": item, "unit": unit, "route": ends[0].get("route"),
               "conversion_ms": ends[0]["ms"], "committed_result_sha256": row["note_sha256"],
               "committed_result_bytes": row["note_bytes"], "committed_convert": row["convert"],
               "note_written_events": 0}
    writes = [event for event in changes if event["change"] == "note_written" and event.get("step") is None]
    receipt["note_written_events"] = len(writes)
    if note:
        data = note["markdown"].encode("utf-8")
        require(len(writes) == 1 and starts[0]["seq"] < writes[0]["seq"] < ends[0]["seq"]
                and writes[0]["note_sha256"] == note["sha256"] == row["note_sha256"] == digest(data)
                and len(data) == row["note_bytes"] and json.loads(row["note"]) == note,
                "committed_conversion_note_mismatch")
    else:
        require(not writes and row["note"] is None and row["note_sha256"] is None and row["note_bytes"] is None,
                "failed_conversion_published_result")
    return receipt


def bytes_in_source(data, entry):
    start, end = entry["start_byte"], entry["end_byte"]
    require(type(start) is int and type(end) is int and 0 <= start < end <= len(data), "invalid_item_range")
    try:
        return data[start:end].decode("utf-8")
    except UnicodeDecodeError as error:
        raise ComparisonError("item_range_splits_utf8") from error


def markdown_boundaries(data):
    """Recognize nonempty runs and keep Markdown's parsed protected blocks whole."""
    lines = data.splitlines(keepends=True)
    positions = [0]
    for line in lines:
        positions.append(positions[-1] + len(line))
    if not lines:
        return {0}
    protected = [token.map for token in MARKDOWN.parse(data.decode("utf-8"))
                 if token.map and token.type in {"fence", "code_block", "table_open", "bullet_list_open",
                                                 "ordered_list_open", "html_block"}]
    if lines[0].strip() == b"---":
        closing_line = next((index for index, line in enumerate(lines[1:], 1)
                             if line.strip() in (b"---", b"...")), None)
        if closing_line is not None:
            protected.append([0, closing_line + 1])
    return {0, len(data)} | {positions[index] for index in range(1, len(lines))
                             if not lines[index - 1].strip() and lines[index].strip()
                             and not any(start < index < end for start, end in protected)}


def inspect_handoff(source, sidecar, structured):
    if RESERVED.search(source.decode("utf-8")):
        raise ComparisonError("reserved_source_marker")
    if not structured:
        require(sidecar is None, "unexpected_candidate_sidecar")
        return {"chunks": 0, "items": 0, "block_boundaries": len(markdown_boundaries(source))}
    require(isinstance(sidecar, dict), "candidate_sidecar_missing")
    require(sidecar["markdown_sha256"] == digest(source), "sidecar_source_body_digest_mismatch")
    require(sidecar["status"] == "ready", sidecar.get("reason") or "candidate_handoff_refused")
    chunks, items = sidecar["chunks"], sidecar["items"]
    require(isinstance(chunks, list) and chunks and isinstance(items, list) and items, "candidate_handoff_incomplete")
    boundaries = markdown_boundaries(source)
    for item in items:
        bytes_in_source(source, item)
        require(isinstance(item["headings"], list) and isinstance(item["location"], dict), "invalid_item_provenance")
    require(len({item["id"] for item in items}) == len(items), "duplicate_source_item_identifier")
    cursor = 0
    for chunk in chunks:
        start, end, headings = (chunk[key] for key in ("start_byte", "end_byte", "headings"))
        require(type(start) is int and type(end) is int and start == cursor and end > start
                and start in boundaries and end in boundaries, "chunk_breaks_block_or_utf8_coverage")
        require(isinstance(headings, list) and all(isinstance(heading, str) for heading in headings),
                "invalid_chunk_section_path")
        owners = [item for item in items if item["start_byte"] < end and start < item["end_byte"]]
        require(bool(owners) and all(item["headings"] == headings
                and item["start_byte"] >= start and item["end_byte"] <= end for item in owners),
                "chunk_crosses_item_or_section")
        cursor = end
    require(cursor == len(source), "chunk_coverage_incomplete")
    return {"chunks": len(chunks), "items": len(items), "block_boundaries": len(boundaries)}


def handoff_replays(source, sidecar):
    """Challenge the same pre-dispatch check against independently chosen bad cuts."""
    def chunks_at(cut):
        return [{"start_byte": 0, "end_byte": cut, "headings": sidecar["chunks"][0]["headings"]},
                {"start_byte": cut, "end_byte": len(source), "headings": sidecar["chunks"][-1]["headings"]}]

    utf8_cut = next((index for index, byte in enumerate(source) if byte & 0xc0 == 0x80), None)
    table_cut = next((index for item in sidecar["items"] if item["kind"] == "table"
                      if 0 < (index := source.find(b"\n", item["start_byte"], item["end_byte"]) + 1)
                      < item["end_byte"]), None)
    changes = {"digest": {"markdown_sha256": "0" * 64},
               "utf8_boundary": {"chunks": chunks_at(utf8_cut)} if utf8_cut is not None else None,
               "table_boundary": {"chunks": chunks_at(table_cut)} if table_cut is not None else None}
    results = {}
    for name, change in changes.items():
        if change is None:
            results[name] = outcome("not_run", "fixture_has_no_matching_cut")
            continue
        try:
            inspect_handoff(source, {**sidecar, **change}, True)
        except ComparisonError as error:
            results[name] = outcome("pass", refusal=str(error), consumer_dispatched=False)
        else:
            results[name] = outcome("fail", "tampered_handoff_was_accepted", consumer_dispatched=False)
    return results


def check_out(source, data, chunks):
    """Recover byte ranges from paired OUT markers independently of the Harness's work files."""
    try:
        header, rendered = split_note(data.decode("utf-8"))
        require(header["source_sha256"] == "sha256:" + digest(source), "out_header_source_digest_mismatch")
        body = rendered.encode("utf-8")
        matches = list(OUT_MARKER.finditer(body))
        require(matches and len(matches) % 2 == 0, "out_anchor_pairs_missing")
        guide = body[:matches[0].start()].strip()
        marker = b"<!--mdfy-v3-" + matches[0]["note"] + b"-guide-->"
        require(not guide or guide.startswith(marker + b"\n"), "out_generated_contents_unbound")
        recovering = []
        cursor = 0
        intervals = []
        note_id = matches[0]["note"]
        previous_end = matches[0].start()
        for number, (opening, closing_marker) in enumerate(zip(matches[::2], matches[1::2]), 1):
            require(opening["mode"] == b"open" and closing_marker["mode"] == b"close"
                    and opening["note"] == closing_marker["note"] == note_id
                    and opening["id"] == closing_marker["id"] == str(number).encode("ascii")
                    and b"<a id=" in opening[0] and b"<a id=" not in closing_marker[0]
                    and opening.start() == previous_end, "out_anchor_pairs_not_contiguous")
            fragment = body[opening.end():closing_marker.start()]
            require(fragment and not OUT_MARKER.search(fragment), "out_fragment_empty_or_nested")
            intervals.append([cursor, cursor + len(fragment)])
            recovering.append(fragment)
            cursor += len(fragment)
            previous_end = closing_marker.end()
        require(previous_end == len(body), "out_bytes_after_last_anchor")
        restored = b"".join(recovering)
    except (UnicodeError, ValueError, TypeError, KeyError, YAMLError, ComparisonError) as error:
        reason = str(error) if isinstance(error, ComparisonError) else "out_note_invalid"
        return outcome("fail", reason, structural=False, byte_exact=False), None
    byte_exact = restored == source
    facts = {"byte_exact": byte_exact, "fragment_ranges": intervals, "restored_sha256": digest(restored)}
    if not byte_exact:
        return outcome("fail", "out_restore_differs_from_source", structural=False, **facts), restored
    allowed = markdown_boundaries(source)
    transitions = {right["start_byte"] for left, right in zip(chunks, chunks[1:])
                   if left["headings"] != right["headings"]}
    if any(start not in allowed or end not in allowed for start, end in intervals):
        return outcome("fail", "out_anchor_splits_protected_or_markdown_block", structural=False, **facts), restored
    if any(start < edge < end for start, end in intervals for edge in transitions):
        return outcome("fail", "out_anchor_crosses_candidate_section", structural=False, **facts), restored
    return outcome("pass", structural=True, **facts), restored


class HtmlTables(HTMLParser):
    """Read cells and spans from the emitted Markdown, without the sidecar."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self.rows = None
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table":
            if self.rows is not None:
                raise ValueError("nested HTML table")
            self.rows = []
        elif tag == "tr" and self.rows is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = ["", int(attrs.get("rowspan", "1")), int(attrs.get("colspan", "1"))]
        elif tag == "br" and self.cell is not None:
            self.cell[0] += "\n"

    def handle_data(self, data):
        if self.cell is not None:
            self.cell[0] += data

    def handle_endtag(self, tag):
        if tag in ("th", "td") and self.cell is not None:
            self.row.append(self.cell)
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None
        elif tag == "table" and self.rows is not None:
            self.tables.append(self.rows)
            self.rows = None


def table_grid(rows):
    occupied, cells, spans = {}, {}, []
    for row, entries in enumerate(rows):
        column = 0
        for text, rowspan, colspan in entries:
            while (row, column) in occupied:
                column += 1
            if not 1 <= rowspan <= len(rows) - row or not 1 <= colspan <= 1000:
                raise ValueError("invalid table span")
            cells[row, column] = text
            if rowspan != 1 or colspan != 1:
                spans.append({"row": row, "column": column, "rowspan": rowspan, "colspan": colspan})
            for i in range(row, row + rowspan):
                for j in range(column, column + colspan):
                    if (i, j) in occupied:
                        raise ValueError("overlapping table spans")
                    occupied[i, j] = text
            column += colspan
    width = 1 + max((column for _, column in occupied), default=-1)
    grid = [[cells.get((row, column)) for column in range(width)] for row in range(len(rows))]
    return {"rows": grid, "spans": spans, "occupied": occupied}


def visible_inline(token):
    return "".join(child.content if child.type in {"text", "code_inline", "image"}
                   else "\n" if child.type in {"softbreak", "hardbreak"} else ""
                   for child in token.children or [])


def markdown_tables(tokens, positions):
    rows = None
    for token in tokens:
        if token.type == "table_open":
            rows = []
            span = [positions[token.map[0]], positions[token.map[1]]]
        elif token.type == "tr_open" and rows is not None:
            rows.append([])
        elif token.type == "inline" and rows is not None:
            rows[-1].append([visible_inline(token), 1, 1])
        elif token.type == "table_close":
            yield {**table_grid(rows), "span": span}
            rows = None
        elif token.type == "html_block" and "<table" in token.content.lower():
            parser = HtmlTables()
            try:
                parser.feed(token.content)
                for table in parser.tables:
                    yield {**table_grid(table), "span": [positions[token.map[0]], positions[token.map[1]]]}
            except ValueError:
                continue


def location_matches(actual, expected):
    aliases = {"sheet_name": ("sheet_name", "name"), "anchor": ("address", "anchor"),
               "address": ("address", "anchor"), "end_address": ("end_address", "end_anchor"),
               "from_cell": ("address", "anchor"), "to_cell": ("end_address", "end_anchor")}
    for key in ("page", "slide", "sheet", "sheet_name", "anchor", "address", "end_address", "from_cell", "to_cell"):
        if key in expected and not any(actual.get(name) == expected[key] for name in aliases.get(key, (key,))):
            return False
    if "range" in expected:
        address, _, end_address = expected["range"].partition(":")
        if (actual.get("address"), actual.get("end_address")) != (address, end_address):
            return False
    if "bbox" not in expected:
        return True
    bbox = actual.get("bbox")
    if isinstance(bbox, dict):
        coords = [bbox.get(key) for key in ("l", "t", "r", "b")]
        if str(bbox.get("coord_origin", "")).upper().endswith("BOTTOMLEFT"):
            height = actual.get("page_height", expected.get("page_height", 792))
            if all(isinstance(value, (int, float)) for value in coords):
                coords[1], coords[3] = height - coords[1], height - coords[3]
        bbox = coords
    if not isinstance(bbox, list) or len(bbox) != 4 or not all(isinstance(v, (int, float)) for v in bbox):
        return False
    left, top, right, bottom = expected["bbox"]
    other_l, other_t, other_r, other_b = bbox
    return max(left, other_l) <= min(right, other_r) and max(top, other_t) <= min(bottom, other_b)


def has_literal(text, value):
    text = MARKDOWN_ESCAPES.sub(r"\1", text)
    if value.isdecimal():
        return re.search(r"(?<!\d)" + re.escape(value) + r"(?!\d)", text) is not None
    return " ".join(value.split()) in " ".join(text.split())


def ordered_literals(text, values):
    text = " ".join(MARKDOWN_ESCAPES.sub(r"\1", text).split())
    cursor = 0
    for value in values:
        value = " ".join(value.split())
        cursor = text.find(value, cursor)
        if cursor < 0:
            return False
        cursor += len(value)
    return True


def compare_image(data, probe, original):
    from PIL import Image

    try:
        with Image.open(BytesIO(data)) as converted:
            converted.load()
            expected = probe.get("image_sha256")
            if expected is None or digest(data) == expected:
                return True
            if "image_part" in probe["source"]:
                with ZipFile(original) as archive:
                    raw = archive.read(probe["source"]["image_part"])
                originals = [raw]
            elif original.suffix == ".html":
                originals = [base64.b64decode(value, validate=True) if encoding else unquote_to_bytes(value)
                             for encoding, value in re.findall(
                                 rb'data:image/[a-z+]+(;base64)?,([^"\'<>\s]+)', original.read_bytes())]
            else:
                return False
            for raw in originals:
                if digest(raw) == expected:
                    with Image.open(BytesIO(raw)) as source:
                        return (source.size == converted.size
                                and source.convert("RGBA").tobytes() == converted.convert("RGBA").tobytes())
    except (OSError, ValueError, KeyError):
        return False
    return False


class MarkdownEvidence:
    def __init__(self, data, items, source_path, original):
        self.data = data
        self.text = data.decode("utf-8")
        self.items = items
        self.source_path = source_path
        self.original = original
        self.positions = [0]
        for line in data.splitlines(keepends=True):
            self.positions.append(self.positions[-1] + len(line))
        self.tokens = MARKDOWN.parse(self.text)
        self.tables = list(markdown_tables(self.tokens, self.positions))

    def map_items(self, span):
        start, end = span
        return [item for item in self.items if item["start_byte"] < end and start < item["end_byte"]]

    def asset_links(self):
        for token in self.tokens:
            if token.type == "inline" and token.map:
                span = [self.positions[token.map[0]], self.positions[token.map[1]]]
                for child in token.children or []:
                    if child.type == "image":
                        yield child.attrGet("src"), span
            elif token.type == "html_block":
                span = [self.positions[token.map[0]], self.positions[token.map[1]]]
                for match in re.finditer(r'<img\b[^>]*\bsrc=["\']([^"\']+)["\']', token.content, re.I):
                    yield match[1], span

    def asset(self, probe):
        expected = probe.get("source", {})
        checks = 0
        directory = self.source_path.parent
        for name, span in self.asset_links():
            url = urlsplit(name)
            if url.scheme or url.netloc:
                continue
            path = (directory / unquote(url.path)).resolve()
            if not path.is_relative_to(directory) or not path.is_file():
                continue
            content = path.read_bytes()
            observed_digest = digest(content)
            if re.fullmatch(r"[0-9a-f]{64}", path.stem) and path.stem != observed_digest:
                continue
            if not compare_image(content, probe, self.original):
                continue
            start, end = span
            before = self.data[:start].decode("utf-8")
            after = self.data[end:].decode("utf-8")
            if probe.get("after") and not has_literal(before, probe["after"]):
                continue
            if probe.get("before") and not has_literal(after, probe["before"]):
                continue
            if probe.get("caption") and not has_literal(self.data[max(0, start - 300):end + 300].decode(
                    "utf-8", errors="replace"), probe["caption"]):
                continue
            entries = [item for item in self.map_items(span) if item["kind"] in {"asset", "image", "picture", "scan"}]
            if probe.get("asset_type") == "scan":
                entries = [item for item in entries if item["location"].get("supplement") == "full-page-scan"]
            if self.items and not any(location_matches(item["location"], expected) for item in entries):
                continue
            for key in ("address", "anchor", "from_cell", "to_cell"):
                if key in expected and not has_literal(self.data[start:end].decode("utf-8"), expected[key]):
                    break
            else:
                checks += 1
        return checks == 1

    def section(self, probe):
        headings = []
        occurrence = 0
        for opening, inline in zip(self.tokens, self.tokens[1:]):
            if opening.type != "heading_open":
                continue
            level = int(opening.tag[1:])
            headings = [(depth, title) for depth, title in headings if depth < level]
            title = visible_inline(inline)
            headings.append((level, title))
            if title != probe["starts_with"]:
                continue
            span = [self.positions[opening.map[0]], self.positions[opening.map[1]]]
            path = [name for _, name in headings]
            if path != probe["headings"]:
                continue
            occurrence += 1
            if occurrence != probe.get("occurrence", 1):
                continue
            entries = self.map_items(span)
            if self.items and not any(location_matches(item["location"], probe["source"]) for item in entries):
                continue
            return True
        return False

    def table_probe(self, probe):
        expected = probe.get("source", {})
        caption = probe.get("caption")
        for table in self.tables:
            if table["rows"] != probe["rows"] or table["spans"] != probe.get("spans", []):
                continue
            start, end = table["span"]
            items = [item for item in self.map_items((start, end)) if item["kind"] == "table"]
            if self.items and not any(location_matches(item["location"], expected) for item in items):
                continue
            if caption and not has_literal(self.data[max(0, start - 600):end + 300].decode(
                    "utf-8", errors="replace"), caption):
                continue
            if probe.get("after") and not has_literal(self.data[:start].decode("utf-8"), probe["after"]):
                continue
            if probe.get("before") and not has_literal(self.data[end:].decode("utf-8"), probe["before"]):
                continue
            return table
        return None

    def table_answers(self, probe):
        results = {}
        for answer in probe.get("answers", []):
            row, column = answer["row"], answer["column"]
            passed = False
            for table in self.tables:
                occupied = table["occupied"]
                row_headers = {occupied.get((row, col)) for col in range(column)}
                column_headers = [occupied.get((r, column)) for r in range(row)]
                header_path = answer.get("header_path", [answer["column_header"]])
                table_items = [item for item in self.map_items(table["span"]) if item["kind"] == "table"]
                if self.items and not any(location_matches(item["location"], probe["source"]) for item in table_items):
                    continue
                if (occupied.get((row, column)) == answer["answer"]
                        and answer["row_header"] in row_headers
                        and ordered_path(column_headers, header_path)):
                    passed = True
                    break
            results[answer["question"]] = "pass" if passed else "fail"
        return results

    def source_score(self, probe, metrics, *, downstream):
        kind = probe["kind"]
        if kind == "table":
            table = self.table_probe(probe)
            answers = self.table_answers(probe)
            return outcome("pass" if table is not None else "fail",
                           answers=answers, **({"span": table["span"]} if table is not None else {}))
        if kind == "window_edge":
            return outcome("not_run", "window_trace_requires_consumer")
        if kind == "asset":
            matched = self.asset(probe)
        elif kind == "section":
            matched = self.section(probe)
        elif kind == "ordered":
            matched = ordered_literals(self.text, probe["texts"])
        elif kind == "list":
            depth = -1
            entries = []
            matched = False
            for token in self.tokens:
                if token.type in {"bullet_list_open", "ordered_list_open"}:
                    depth += 1
                elif token.type in {"bullet_list_close", "ordered_list_close"}:
                    if depth == 0:
                        matched = matched or entries == probe["items"]
                        entries = []
                    depth -= 1
                elif token.type == "inline" and depth >= 0:
                    entries.append({"text": visible_inline(token), "depth": depth})
        elif kind == "code":
            expected = probe["text"].replace("\r\n", "\n").replace("\r", "\n")
            matched = any(token.type == "fence" and token.content == (expected if expected.endswith("\n") else expected + "\n")
                          for token in self.tokens)
        elif kind == "front_matter":
            matched = self.data.startswith(probe["text"].encode("utf-8"))
            if downstream:
                matched = probe["text"].encode("utf-8") in self.data
        elif kind == "absent":
            matched = not has_literal(self.text, probe["text"])
        elif kind == "question":
            matched = has_literal(self.text, probe["answer"])
            source = probe.get("source", {})
            if matched and "bytes" in source and self.original.suffix in {".md", ".txt"}:
                start, end = source["bytes"]
                quote = self.original.read_bytes()[start:end].decode("utf-8")
                matched = has_literal(self.text, quote) and has_literal(quote, probe["answer"])
            elif matched and self.items and any(key in source for key in ("page", "sheet", "slide")):
                matched = any(location_matches(item["location"], source) and
                              has_literal(bytes_in_source(self.data, item), probe["answer"]) for item in self.items)
        elif kind in {"ocr", "literal"}:
            matched = has_literal(self.text, probe["text"])
            if kind == "ocr" and self.items:
                regions = metrics.get("ocr_regions", [])
                if regions and not any(isinstance(region.get("text"), str) for region in regions):
                    return outcome("not_run", "ocr_cell_text_not_recorded")
                matched = any(location_matches(region, probe["source"]) and
                              has_literal(region.get("text", ""), probe["text"]) for region in regions)
            if matched and kind == "literal" and self.items and any(
                    key in probe.get("source", {}) for key in ("page", "sheet", "slide")):
                matched = any(location_matches(item["location"], probe["source"]) and
                              has_literal(bytes_in_source(self.data, item), probe["text"]) for item in self.items)
            if matched and "occurrences" in probe:
                visible = " ".join(MARKDOWN_ESCAPES.sub(r"\1", self.text).split())
                matched = visible.count(" ".join(probe["text"].split())) == probe["occurrences"]
            if matched and ("before" in probe or "after" in probe):
                ordered = [value for value in (probe.get("after"), probe["text"], probe.get("before")) if value]
                matched = ordered_literals(self.text, ordered)
        else:
            return outcome("not_run", "unknown_manifest_probe")
        return outcome("pass" if matched else "fail")


def ordered_path(actual, expected):
    values = iter(actual)
    return all(any(candidate == value for candidate in values) for value in expected)


def score(source, probes, path, original, sidecar=None, *, downstream=False):
    sidecar = sidecar or {}
    evidence = MarkdownEvidence(source, sidecar.get("items") or [], path, original)
    return {probe["id"]: evidence.source_score(probe, sidecar.get("metrics") or {}, downstream=downstream)
            for probe in probes}


def unruns(probes, reason):
    return {probe["id"]: outcome("not_run", reason) for probe in probes}


def local_environment():
    """Pin the executable search path and omit unrelated settings and credentials."""
    base = {name: os.environ[name] for name in ("PATH", "LANG", "LC_ALL", "SYSTEMROOT") if name in os.environ}
    return clean_environment(base, PYTHONDONTWRITEBYTECODE="1")


def run_command(command, directory, placeholders, allowed, timeout, sampler, role):
    if not command:
        return outcome("not_run", f"{role}_command_unavailable")
    environment = local_environment()
    environment.update({name: os.environ[name] for name in allowed if name in os.environ})
    environment.update({name: str(path) for name, path in placeholders.items() if path is not None})
    environment["PWD"] = str(directory)
    argv = [str(placeholders[token[1:-1]]) if token.startswith("{") and token.endswith("}")
            and token[1:-1] in placeholders else token for token in command
            if not (token == "{CHUNKS}" and placeholders["CHUNKS"] is None)]
    started = monotonic()
    sampler.stage = role
    try:
        with (directory / f"{role}.stdout").open("wb") as stdout, (directory / f"{role}.stderr").open("wb") as stderr:
            process = subprocess.Popen(argv, cwd=directory, env=environment, stdout=stdout,
                                       stderr=stderr, start_new_session=True)
            sampler.roots.add(process.pid)
            try:
                status = process.wait(timeout=timeout)
            finally:
                stop_process(process)
                sampler.roots.discard(process.pid)
    except FileNotFoundError:
        return outcome("not_run", f"{role}_command_unavailable", elapsed_ms=ms(started))
    except subprocess.TimeoutExpired:
        return outcome("fail", f"{role}_timeout", elapsed_ms=ms(started))
    except OSError as error:
        return outcome("fail", f"{role}_{type(error).__name__}", elapsed_ms=ms(started))
    return outcome("pass" if status == 0 else "fail", None if status == 0 else f"{role}_exit",
                   exit_status=status, elapsed_ms=ms(started))


def auxiliary_json(path):
    if not path.is_file():
        return outcome("not_run", "observation_unavailable")
    try:
        return outcome("pass", observation=read_json(path))
    except (ValueError, OSError):
        return outcome("fail", "invalid_observation_json")


def freeze_windows(item, attempt, source):
    results = {}
    boundaries = markdown_boundaries(source)
    for probe in item["probes"]:
        if probe["kind"] != "window_edge":
            continue
        protected = probe.get("protected_probe_id", probe.get("table_probe"))
        table = attempt["conversion_scores"].get(protected, {})
        if "span" in table:
            start, end = table["span"]
        else:
            # The reference can preserve a physical table block while losing its cell structure.
            visible = MarkdownEvidence(source, [], None, None)
            definition = next((entry for entry in item["probes"] if entry["id"] == protected), {})
            neighbors = probe.get("after"), probe.get("before")
            caption = definition.get("caption")
            found = [candidate["span"] for candidate in visible.tables
                     if (not neighbors[0] or has_literal(source[:candidate["span"][0]].decode("utf-8"), neighbors[0]))
                     and (not neighbors[1] or has_literal(source[candidate["span"][1]:].decode("utf-8"), neighbors[1]))
                     and (not caption or has_literal(source[max(0, candidate["span"][0] - 500):
                                                             candidate["span"][1]].decode("utf-8", "ignore"), caption))]
            if len(found) != 1:
                continue
            start, end = found[0]
        end = min((border for border in boundaries if border >= end), default=len(source))
        limit = probe.get("runner_window_max_characters")
        if limit and start in boundaries and len(source[start:end].decode("utf-8")) > limit:
            edges = {"start": start, "end": end}
            results[probe["id"]] = [edges[name] for name in probe["window_edges"]]
    return results


def observed_windows(item, attempt, trace, frozen):
    if not isinstance(trace, dict):
        return
    edges = trace.get("window_edges")
    if not isinstance(edges, list) or not all(type(value) is int for value in edges):
        return
    for probe in item["probes"]:
        if probe["kind"] != "window_edge":
            continue
        expected = frozen.get(probe["id"])
        if expected is None:
            attempt["out_scores"][probe["id"]] = outcome("not_run", "window_edge_not_frozen")
            continue
        attempt["out_scores"][probe["id"]] = outcome("pass" if set(expected) <= set(edges) else "fail",
                                                      expected_edges=expected, observed_edges=edges)


def downstream(args, item, original, attempt, directory, sampler):
    if attempt["handoff"]["status"] != "pass":
        return
    work = directory / "consumer"
    validator_work = directory / "validator"
    work.mkdir()
    validator_work.mkdir()
    exported = directory / "SOURCE"
    finished = work / "OUT"
    base = {"SOURCE": exported, "OUT": finished, "WORK": work,
            "CHUNKS": directory / "CHUNKS" if (directory / "CHUNKS").is_file() else None}
    if args.master_prompt:
        base["MASTER_PROMPT"] = args.master_prompt
    source = exported.read_bytes()
    chunks = read_json(base["CHUNKS"]) if base["CHUNKS"] else []
    frozen_edges = freeze_windows(item, attempt, source)
    write_json(directory / "window-expectations.json", frozen_edges)
    try:
        attempt["consumer"] = run_command(args.consumer, work, base, args.downstream_env,
                                          args.downstream_timeout, sampler, "consumer")
        attempt["egress"]["consumer"] = auxiliary_json(work / "egress.json")
        trace = auxiliary_json(work / "segmentation.json")
        attempt["segmentation"] = trace
        if finished.is_file():
            data = finished.read_bytes()
            attempt["consumer"].update(out_sha256=digest(data), out_bytes=len(data))
            attempt["out_structure"], restored = check_out(source, data, chunks)
            if restored is not None:
                attempt["out_scores"] = score(restored, item["probes"], exported, original, downstream=True)
            else:
                attempt["out_scores"] = unruns(item["probes"], "out_anchor_body_unreadable")
            observed_windows(item, attempt, trace.get("observation"), frozen_edges)
        elif attempt["consumer"]["status"] == "pass":
            attempt["consumer"].update(status="fail", reason="consumer_did_not_write_out")
        if not finished.is_file():
            attempt["validator"] = outcome("not_run", "out_unavailable")
            return
        verdict_path = validator_work / "verdict.json"
        attempt["validator"] = run_command(args.validator, validator_work,
                                           {**base, "WORK": validator_work, "VERDICT": verdict_path},
                                           args.downstream_env, args.downstream_timeout, sampler, "validator")
        attempt["egress"]["validator"] = auxiliary_json(validator_work / "egress.json")
        if verdict_path.is_file():
            verdict = read_json(verdict_path)
            attempt["validator"]["verdict"] = verdict
            if verdict.get("byte_exact") is not True or verdict.get("structural") is not True:
                attempt["validator"].update(status="fail", reason="independent_validator_rejected_out")
        elif attempt["validator"]["status"] == "pass":
            attempt["validator"].update(status="fail", reason="validator_did_not_write_verdict")
    finally:
        require(exported.is_file() and digest(exported.read_bytes()) == attempt["source_markdown_sha256"],
                "consumer_changed_exported_source")
        if base["CHUNKS"]:
            require(base["CHUNKS"].is_file() and digest(base["CHUNKS"].read_bytes()) == attempt["chunks_sha256"],
                    "consumer_changed_exported_chunks")


def retain_base(directory, snapshot, attempt):
    note = snapshot["note"]
    data = note["markdown"].encode("utf-8")
    attempt["conversion_note_sha256"] = digest(data)
    attempt["conversion_note_bytes"] = len(data)
    (directory / "CONVERSION.md").write_bytes(data)
    header = note["header"]
    require(header["sha256"] == snapshot["sha256"], "conversion_header_source_mismatch")
    source = markdown_body(data, header)
    (directory / "SOURCE").write_bytes(source)
    attempt["source_markdown_sha256"] = digest(source)
    attempt["source_markdown_bytes"] = len(source)
    attempt["converter"] = header.get("converter")
    return source


def load_candidate(directory, backing, item, snapshot):
    if backing is None:
        return None
    name = f"{item['sha256']}.{snapshot['epoch']}"
    sidecar_path = backing / f"{name}.json"
    assets_path = backing / f"{name}.assets"
    if assets_path.is_dir():
        shutil.copytree(assets_path, directory / assets_path.name)
    if not sidecar_path.is_file():
        return None
    sidecar = read_json(sidecar_path)
    shutil.copyfile(sidecar_path, directory / "item-map.json")
    require(sidecar["source_sha256"] == item["sha256"], "candidate_sidecar_original_digest_mismatch")
    return sidecar


def page_evidence(args, offset, log, snapshot):
    role = snapshot.get("models", {}).get("page")
    facts = {"role_configured": role, **(args.page_info if role else {}),
             "page_trace_starts": log.count(b"][PAGE_MODEL_STARTED]"),
             "page_trace_accepts": log.count(b"][PAGE_MODEL_ACCEPTED]"),
             "page_trace_refusals": log.count(b"][PAGE_MODEL_REFUSED]")}
    if args.page_receipts and args.page_receipts.is_file():
        with args.page_receipts.open("rb") as stream:
            stream.seek(offset)
            rows = [json.loads(line) for line in stream if line.strip()]
        return outcome("pass", **facts, observed_requests=len(rows), observed_request_bytes=sum(
            row["bytes"] for row in rows), payload_kinds=sorted({row.get("mode", "unparsed") for row in rows}),
            receipts=rows)
    return outcome("not_run", "page_egress_observer_unavailable" if role else "page_role_not_configured", **facts)


def conversion_attempt(args, api, item, file_path, directory, backing, previous, arm, condition, *,
                       eligible, source_revision):
    directory.mkdir()
    started = monotonic()
    expected_sha = item["sha256"]
    attempt = {"fixture": item["id"], "format": item["kind"], "arm": arm, "attempt": condition,
               "source_sha256": expected_sha, "candidate_eligible": eligible, "service_pid": api.process.pid,
               "module_source_sha256_at_start": source_revision,
               "service_startup_ms": api.startup_ms if condition == "cold" else None,
               "conversion": outcome("not_run", "conversion_not_observed"),
               "handoff": outcome("not_run", "conversion_not_observed"),
               "consumer": outcome("not_run", "verified_handoff_unavailable"),
               "validator": outcome("not_run", "out_unavailable"),
               "out_structure": outcome("not_run", "out_unavailable"),
               "conversion_scores": unruns(item["probes"], "conversion_unavailable"),
               "out_scores": unruns(item["probes"], "out_unavailable"),
               "egress": {"docling_worker": outcome("not_run", "candidate_worker_not_observed"),
                          "other_conversion": outcome("not_run", "conversion_not_observed"),
                          "consumer": outcome("not_run", "consumer_not_run"),
                          "validator": outcome("not_run", "validator_not_run")}}
    sampler = RssSampler(api.process.pid, args.sample_interval)
    service_log = directory.parent / "service.log"
    log_offset = service_log.stat().st_size
    egress_offset = args.page_receipts.stat().st_size if args.page_receipts and args.page_receipts.is_file() else 0
    snapshot = {}
    try:
        with sampler:
            require(digest(file_path.read_bytes()) == expected_sha, "fixture_digest_changed")
            if previous is None:
                request = {"path": str(file_path), "wait_seconds": 0}
                if item["kind"] != "pdf":
                    hint = item["kind"] if item["kind"] in STRUCTURED else "text"
                    request.update(format=hint, expected_sha256=expected_sha, submission_id=str(uuid4()))
                submitted = api.call("POST", "/v1/notes", request)
            else:
                submitted = api.call("POST", f"/v1/notes/{expected_sha}/again", {"wait_seconds": 0})
            write_json(directory / "submission.json", submitted)
            snapshot = api.final(expected_sha, previous["epoch"] if previous else None, args.timeout)
            require(snapshot["sha256"] == expected_sha, "http_result_source_digest_mismatch")
            write_json(directory / "http-result.json", snapshot)
            events = api.changes(expected_sha)
            write_json(directory / "changes.json", events)
            attempt["conversion_elapsed_ms"] = ms(started)
            commit = independent_commit(directory.parent / "instance", snapshot, events, previous)
            write_json(directory / "commit.json", commit)
            attempt.update(epoch=commit["epoch"], unit=commit["unit"], route=commit["route"])
            if snapshot["note"]:
                source = retain_base(directory, snapshot, attempt)
                require(attempt["conversion_note_sha256"] == commit["committed_result_sha256"]
                        and attempt["conversion_note_bytes"] == commit["committed_result_bytes"],
                        "committed_result_sha256_or_size_mismatch")
                attempt["conversion"] = outcome("pass", elapsed_ms=commit["conversion_ms"],
                                                base_bytes=attempt["source_markdown_bytes"],
                                                result_bytes=commit["committed_result_bytes"])
            else:
                source = None
                attempt["conversion"] = outcome("fail", snapshot["stages"]["convert"].get("reason") or snapshot["reason"],
                                                elapsed_ms=commit["conversion_ms"])
            sidecar = load_candidate(directory, backing, item, snapshot)
            if sidecar is not None:
                attempt["candidate_metrics"] = sidecar.get("metrics")
                attempt["candidate_versions"] = sidecar.get("versions")
                observed = (sidecar.get("metrics") or {}).get("egress")
                if observed is not None:
                    attempt["egress"]["docling_worker"] = outcome("pass", observation=observed)
            observed_candidate = "docling-comparison" in (attempt.get("route"), attempt.get("converter"))
            attempt["candidate_selected"] = observed_candidate or sidecar is not None
            if eligible != attempt["candidate_selected"]:
                attempt["eligibility"] = outcome("fail", "candidate_route_expectation_mismatch")
            else:
                attempt["eligibility"] = outcome("pass")
            if source is None:
                return attempt
            usable_sidecar = sidecar if sidecar and sidecar.get("markdown_sha256") == digest(source) else None
            attempt["conversion_scores"] = score(source, item["probes"], directory / "SOURCE", file_path, usable_sidecar)
            handoff_start = monotonic()
            try:
                require(attempt["eligibility"]["status"] == "pass", "candidate_route_expectation_mismatch")
                result = inspect_handoff(source, sidecar, eligible)
                if result["chunks"]:
                    write_json(directory / "CHUNKS", sidecar["chunks"])
                    attempt["chunks_sha256"] = digest((directory / "CHUNKS").read_bytes())
                    if args.controls:
                        attempt["handoff_replays"] = handoff_replays(source, sidecar)
                attempt["handoff"] = outcome("pass", elapsed_ms=ms(handoff_start), **result)
            except (ComparisonError, KeyError, TypeError, ValueError) as error:
                reason = str(error) if isinstance(error, ComparisonError) else "candidate_handoff_malformed"
                attempt["handoff"] = outcome("fail", reason, elapsed_ms=ms(handoff_start))
            downstream(args, item, file_path, attempt, directory, sampler)
    except ComparisonError as error:
        attempt["technical_failure"] = outcome("fail", str(error))
    except (OSError, ValueError, KeyError, TypeError, YAMLError, sqlite3.Error, http.client.HTTPException) as error:
        attempt["technical_failure"] = outcome("fail", type(error).__name__)
    finally:
        attempt["end_to_end_ms"] = ms(started)
        attempt["rss"] = sampler.report()
        with service_log.open("rb") as stream:
            stream.seek(log_offset)
            log = stream.read()
        (directory / "conversion.log").write_bytes(log)
        if b"][DOCLING_COMPARISON_EXTRACTED]" in log:
            attempt["egress"]["docling_worker"] = outcome("pass", outbound_requests=0, recipients=[],
                source="successful extraction under the worker's mandatory network-denial sandbox")
        try:
            attempt["egress"]["other_conversion"] = page_evidence(args, egress_offset, log, snapshot)
        except (OSError, KeyError, ValueError):
            attempt["egress"]["other_conversion"] = outcome("fail", "page_observation_unreadable")
        write_json(directory / "receipt.json", attempt)
    return attempt


def prepare_environment(args, arm, item, directory, *, control=None):
    configured = {name: os.environ[name] for name in args.page_env if name in os.environ}
    if args.pandoc:
        configured["MEMORY_OS_LOCAL_DOCUMENT_PANDOC"] = str(args.pandoc)
    backing = None
    if arm == "candidate":
        backing = directory / "candidate"
        backing.mkdir()
        allowed = {item["sha256"]: item["kind"]} if item["kind"] in STRUCTURED and control != "unlisted" else {}
        write_json(backing / "allow.json", allowed)
        python = backing / "unavailable-python" if control == "worker_unavailable" else args.docling_python
        configured.update(MEMORY_OS_T325_DIRECTORY=str(backing), MEMORY_OS_T325_PYTHON=str(python),
                          MEMORY_OS_T325_TOKENIZER=str(args.tokenizer))
    if control in {"restricted", "page_limited"}:
        for name in PAGE_ENV:
            configured.pop(name, None)
        configured.update(MEMORY_OS_RESTRICT_MODEL_ACCESS="1", MEMORY_OS_ALLOWED_SHA256=item["sha256"],
                          MEMORY_OS_ALLOWED_MODEL="comparison-control")
        if control == "page_limited":
            configured["MEMORY_OS_ALLOWED_PAGES"] = "1"
    if control == "historical_pilot":
        configured.update(MEMORY_OS_DOCLING_PYTHON=str(args.docling_python),
                          MEMORY_OS_DOCLING_ALLOWED_SHA256=item["sha256"])
    return clean_environment(local_environment(), **configured), backing


def run_pair(args, fixture, source, directory, arm, *, control=None):
    directory.mkdir(parents=True)
    source_revision = module_fingerprint()
    environment, backing = prepare_environment(args, arm, fixture, directory, control=control)
    attempts = []
    try:
        with service(directory, environment) as api:
            status = api.call("GET", "/v1/status")
            write_json(directory / "status.json", status)
            require(status["models"]["text"] is False, "in_service_description_is_enabled")
            previous = None
            for condition in ATTEMPTS:
                if condition == "warm" and (not previous or "epoch" not in previous):
                    break
                eligible = (arm == "candidate" and fixture["kind"] in STRUCTURED
                            and control in (None, "worker_unavailable"))
                attempt = conversion_attempt(args, api, fixture, source, directory / condition, backing,
                                             previous, arm, condition, eligible=eligible,
                                             source_revision=source_revision)
                attempts.append(attempt)
                previous = attempt
                print(json.dumps({"fixture": fixture["id"], "arm": arm, "attempt": condition,
                                  "conversion": attempt["conversion"]["status"],
                                  "handoff": attempt["handoff"]["status"],
                                  **({"control": control} if control else {})}), flush=True)
    except (OSError, ValueError, KeyError, ComparisonError) as error:
        startup = outcome("fail", str(error) if isinstance(error, ComparisonError) else type(error).__name__)
        write_json(directory / "service-failure.json", startup)
    for condition in ATTEMPTS[len(attempts):]:
        attempts.append({"fixture": fixture["id"], "format": fixture["kind"], "arm": arm, "attempt": condition,
                         "conversion": outcome("not_run", "service_or_previous_epoch_unavailable")})
    if control == "historical_pilot":
        for attempt in attempts:
            if attempt.get("converter") != "docling":
                attempt["historical_pilot"] = outcome("fail", "historical_pilot_output_unobserved")
            else:
                attempt["historical_pilot"] = outcome("pass")
        last = attempts[-1]
        result = outcome("not_run", "historical_pilot_saved_note_unavailable")
        if last["historical_pilot"]["status"] == "pass":
            try:
                with service(directory, environment, replay=True) as api:
                    snapshot = api.call("GET", f"/v1/notes/{fixture['sha256']}")
                    events = api.changes(fixture["sha256"])
                    existing = read_json(directory / last["attempt"] / "changes.json")
                    require(snapshot["final"] and snapshot["epoch"] == last["epoch"]
                            and snapshot["note"]["header"]["converter"] == "docling"
                            and digest(snapshot["note"]["markdown"].encode("utf-8"))
                            == snapshot["note"]["sha256"] == last["conversion_note_sha256"]
                            and events == existing, "historical_pilot_saved_note_changed_on_replay")
                    result = outcome("pass", epoch=snapshot["epoch"], note_sha256=snapshot["note"]["sha256"],
                                     previous_service_pid=last["service_pid"], replay_service_pid=api.process.pid,
                                     operation=snapshot["operation"])
            except (OSError, ValueError, KeyError, TypeError, ComparisonError) as error:
                result = outcome("fail", str(error) if isinstance(error, ComparisonError) else type(error).__name__)
        last["historical_saved_replay"] = result
        write_json(directory / "historical-saved-replay.json", result)
    return attempts


def format_verdicts(attempts, fixtures):
    verdicts = {}
    indexed = {(entry["fixture"], entry["arm"], entry["attempt"]): entry for entry in attempts}
    for fixture in fixtures:
        kind = fixture["kind"]
        verdict = verdicts.setdefault(kind, {"failed": [], "incomplete": []})
        for condition in ATTEMPTS:
            label = f"{fixture['id']}/{condition}"
            candidate = indexed.get((fixture["id"], "candidate", condition), {})
            reference = indexed.get((fixture["id"], "reference", condition), {})
            for arm, entry in (("reference", reference), ("candidate", candidate)):
                for stage in ("conversion", "handoff", "consumer", "validator", "out_structure"):
                    status = entry.get(stage, {}).get("status")
                    if status == "fail":
                        verdict["failed"].append(f"{label}/{arm}/{stage}")
                    elif status != "pass":
                        verdict["incomplete"].append(f"{label}/{arm}/{stage}")
                if entry.get("technical_failure"):
                    verdict["failed"].append(f"{label}/{arm}/technical_failure")
            for probe in fixture["probes"]:
                for field in ("conversion_scores", "out_scores"):
                    if field == "conversion_scores" and probe["kind"] == "window_edge":
                        continue
                    check = candidate.get(field, {}).get(probe["id"], {})
                    ref = reference.get(field, {}).get(probe["id"], {})
                    required = f"{label}/{field}/{probe['id']}"
                    if check.get("status") == "fail" or "fail" in check.get("answers", {}).values():
                        verdict["failed"].append(required)
                    elif check.get("status") != "pass":
                        verdict["incomplete"].append(required)
                    if probe["kind"] in {"section", "question", "table"}:
                        if ref.get("status") == "pass" and check.get("status") == "fail":
                            verdict["failed"].append(required + "/reference_regression")
                        if any(ref_answer == "pass" and check.get("answers", {}).get(question) == "fail"
                               for question, ref_answer in ref.get("answers", {}).items()):
                            verdict["failed"].append(required + "/reference_table_answer_regression")
    for verdict in verdicts.values():
        verdict["status"] = ("incomplete" if verdict["incomplete"] else "not_qualified"
                             if verdict["failed"] else "qualified")
    return verdicts


def rescore(directory):
    """Read existing evidence without launching services, consumers or validators."""
    manifest = read_json(directory / "manifest.json")
    fixtures = {item["id"]: item for item in manifest["fixtures"]}
    report = read_json(directory / "run.json")
    for attempt in report["attempts"]:
        fixture = fixtures[attempt["fixture"]]
        attempt_root = directory / fixture["id"] / attempt["arm"] / attempt["attempt"]
        exported = attempt_root / "SOURCE"
        if not exported.is_file():
            continue
        source = exported.read_bytes()
        require(digest(source) == attempt["source_markdown_sha256"], "retained_source_digest_mismatch")
        item_map = attempt_root / "item-map.json"
        sidecar = read_json(item_map) if item_map.is_file() else None
        if sidecar is not None:
            require(sidecar["source_sha256"] == fixture["sha256"], "retained_sidecar_original_digest_mismatch")
            if sidecar.get("markdown_sha256") != digest(source):
                sidecar = None
        original = directory / "originals" / fixture["filename"]
        require(digest(original.read_bytes()) == fixture["sha256"], "retained_original_digest_mismatch")
        attempt["conversion_scores"] = score(source, fixture["probes"], exported, original, sidecar)
        frozen = freeze_windows(fixture, attempt, source)
        if frozen:
            attempt["window_expectations"] = frozen
        out = attempt_root / "consumer" / "OUT"
        if out.is_file():
            chunks_path = attempt_root / "CHUNKS"
            chunks = read_json(chunks_path) if chunks_path.is_file() else []
            attempt["out_structure"], restored = check_out(source, out.read_bytes(), chunks)
            if restored is not None:
                attempt["out_scores"] = score(restored, fixture["probes"], exported, original, downstream=True)
            else:
                attempt["out_scores"] = unruns(fixture["probes"], "out_anchor_body_unreadable")
            segmentation = auxiliary_json(attempt_root / "consumer" / "segmentation.json")
            observed_windows(fixture, attempt, segmentation.get("observation"), frozen)
    selected_ids = {attempt["fixture"] for attempt in report["attempts"]}
    report["formats"] = format_verdicts(report["attempts"], [fixtures[key] for key in fixtures if key in selected_ids])
    report["rescore_driver_sha256"] = digest(Path(__file__).read_bytes())
    write_json(directory / "offline-scores.json", report)


def argv_option(value):
    try:
        command = json.loads(value) if value.startswith("[") else shlex.split(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected a JSON argv array or quoted arguments") from error
    if not isinstance(command, list) or not command or not all(isinstance(token, str) and token for token in command):
        raise argparse.ArgumentTypeError("expected nonempty argv strings")
    return command


def absolute_path(value):
    path = Path(value)
    if not path.is_absolute():
        raise argparse.ArgumentTypeError("expected an absolute path")
    return path


def page_configuration(args):
    if "KOS_MODELS_CONFIG" in args.page_env and (raw_path := os.environ.get("KOS_MODELS_CONFIG")):
        path = Path(raw_path)
        require(path.is_absolute() and path.is_file(), "pinned_models_file_unavailable")
        with path.open("rb") as stream:
            document = tomllib.load(stream)
        require(document.get("instance", {}).get("layer") == "synthetic", "models_file_layer_not_synthetic")
        jobs = document.get("jobs", {})
        require(all(not job.get("use") and not job.get("same_as") for name, job in jobs.items()
                    if name != "read_pages"), "models_file_has_non_page_job")
        choice = jobs.get("read_pages", {}).get("use", [])
        info = {"models_config_sha256": fingerprint(path)}
        if choice:
            provider, _, model = choice[0].partition(":")
            providers = document.get("providers", {})
            settings = providers.get(provider, {})
            upstream = providers.get(settings.get("forwards_to"), settings)
            info.update(configured_model=model, configured_recipient=urlsplit(upstream.get("base_url", "")).hostname)
        return info
    endpoint = os.environ.get("MEMORY_OS_PAGE_ENDPOINT") if "MEMORY_OS_PAGE_ENDPOINT" in args.page_env else None
    model = os.environ.get("MEMORY_OS_PAGE_MODEL") if "MEMORY_OS_PAGE_MODEL" in args.page_env else None
    return {"configured_model": model, "configured_recipient": urlsplit(endpoint).hostname if endpoint else None}


def parse_args(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, metavar="NEW_DIRECTORY")
    parser.add_argument("--rescore", action="store_true",
                        help="score an existing evidence directory offline and write offline-scores.json")
    parser.add_argument("--docling-python", type=absolute_path, help="pinned Docling interpreter")
    parser.add_argument("--tokenizer", type=absolute_path, help="pinned local tokenizer path")
    parser.add_argument("--pandoc", type=absolute_path, help="existing local HTML reader executable")
    parser.add_argument("--weights", action="append", default=[], type=absolute_path,
                        help="additional pinned worker weight paths to fingerprint")
    parser.add_argument("--case", action="append", default=[], metavar="FIXTURE_ID")
    parser.add_argument("--arm", action="append", default=[], choices=ARMS)
    parser.add_argument("--controls", action="store_true", help="also exercise candidate allowlist and restricted routes")
    parser.add_argument("--historical-pilot", action="store_true", help="also exercise the isolated historical pilot")
    parser.add_argument("--timeout", type=float, default=900, help="conversion wait in seconds")
    parser.add_argument("--sample-interval", type=float, default=0.1, help="RSS sample interval in seconds")
    parser.add_argument("--page-env", action="append", default=[], choices=sorted(PAGE_ENV),
                        help="explicitly inherit one pinned legacy page-role variable")
    parser.add_argument("--page-receipts", type=absolute_path,
                        help="JSONL from an already-authorized counting proxy dedicated to this comparison")
    parser.add_argument("--consumer", type=argv_option, help="existing Harness argv, optionally with {SOURCE}, {OUT}, "
                        "{WORK}, {CHUNKS} as exact arguments")
    parser.add_argument("--master-prompt", type=absolute_path, help="pinned prompt inspected in the run receipt and "
                        "passed as MASTER_PROMPT to the downstream commands")
    parser.add_argument("--validator", type=argv_option, help="existing independent validator argv; write "
                        '{VERDICT} as {"byte_exact":true,"structural":true} only when both checks pass')
    parser.add_argument("--downstream-env", action="append", default=[], metavar="VARIABLE",
                        help="explicitly inherit one variable for the supplied downstream commands")
    parser.add_argument("--downstream-timeout", type=float, default=1200, help="seconds per consumer or validator")
    args = parser.parse_args(arguments)
    if args.rescore:
        return args
    args.arm = args.arm or list(ARMS)
    if ("candidate" in args.arm or args.controls or args.historical_pilot) and not (args.docling_python and args.tokenizer):
        parser.error("candidate checks require --docling-python and --tokenizer")
    if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) for name in args.downstream_env):
        parser.error("--downstream-env takes exact environment variable names")
    if not (args.sample_interval > 0 and args.timeout > 0 and args.downstream_timeout > 0):
        parser.error("timeouts and RSS sampling interval must be positive")
    try:
        args.page_info = page_configuration(args)
    except (ComparisonError, OSError, ValueError, TypeError, AttributeError):
        parser.error("page configuration must be a readable synthetic instance with only the page job configured")
    return args


def main(arguments=None):
    args = parse_args(arguments)
    if args.rescore:
        rescore(args.evidence.resolve())
        return 0
    from t325_corpus import make_corpus

    directory = args.evidence.resolve()
    directory.mkdir()
    originals = directory / "originals"
    manifest = make_corpus(originals)
    write_json(directory / "manifest.json", manifest)
    fixtures = manifest["fixtures"]
    unknown_cases = set(args.case) - {item["id"] for item in fixtures}
    if unknown_cases:
        raise SystemExit("unknown fixture: " + ", ".join(sorted(unknown_cases)))
    selected = [fixture for fixture in fixtures if not args.case or fixture["id"] in args.case]
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, check=True, text=True)
    report = {"module_revision": revision.stdout.strip(), "driver_sha256": digest(Path(__file__).read_bytes()),
              "manifest_sha256": digest((directory / "manifest.json").read_bytes()),
              "module_source_sha256_at_start": module_fingerprint(),
              "interpreter_sha256": fingerprint(args.docling_python), "tokenizer_sha256": fingerprint(args.tokenizer),
              "master_prompt_sha256": fingerprint(args.master_prompt),
              "weight_sha256": [fingerprint(path) for path in args.weights],
              "pandoc_sha256": fingerprint(args.pandoc),
              "run_settings": {"arms": args.arm, "cache_order": list(ATTEMPTS),
                               "cache_policy": "fresh service and empty instance for cold; new epoch in the same "
                               "process for warm; per-conversion child; installed weights retained; fresh consumer OUT",
                               "page_env": args.page_env, "page_configuration": args.page_info,
                               "conversion_timeout_s": args.timeout,
                               "downstream_timeout_s": args.downstream_timeout,
                               "rss_period_ms": round(args.sample_interval * 1000),
                               "consumer_command_configured": args.consumer is not None,
                               "validator_command_configured": args.validator is not None},
              "attempts": [], "controls": []}
    write_json(directory / "run.json", report)
    for fixture in selected:
        source = originals / fixture["filename"]
        require(source.resolve().is_relative_to(originals), "fixture_filename_outside_originals")
        for arm in ARMS:
            if arm in args.arm:
                attempts = run_pair(args, fixture, source, directory / fixture["id"] / arm, arm)
                report["attempts"].extend(attempts)
                write_json(directory / "run.json", report)
    controls = (["unlisted", "restricted", "page_limited", "worker_unavailable"] if args.controls else []) + (
        ["historical_pilot"] if args.historical_pilot else [])
    if controls:
        fixture = next(item for item in fixtures if item["id"] == "pdf-digital")
        source = originals / fixture["filename"]
        args.consumer = args.validator = None
        for control in controls:
            arm = "reference" if control == "historical_pilot" else "candidate"
            attempts = run_pair(args, fixture, source, directory / "controls" / control, arm, control=control)
            report["controls"].append({"control": control, "attempts": attempts})
            write_json(directory / "run.json", report)
    report["formats"] = format_verdicts(report["attempts"], selected)
    report["module_source_sha256_at_end"] = module_fingerprint()
    write_json(directory / "run.json", report)
    print(json.dumps({"formats": {kind: verdict["status"] for kind, verdict in report["formats"].items()}},
                     sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
