"""Isolated real-provider probe. Verify content in memory at the transport boundary."""

import base64
import json
import os
import sqlite3
import subprocess
import threading
from hashlib import sha256
from pathlib import Path


def native_segments(page):
    """Independent probe projection for the known fixtures, including clipped, zero-area glyphs."""
    from ctypes import cast, c_void_p

    from pypdfium2 import raw
    from memory_os.converters.pdf_geometry import page_objects

    text = page.get_textpage()
    geometry = page_objects(page)
    segments = [""]
    omitted = False
    for index in range(text.count_chars()):
        char = chr(raw.FPDFText_GetUnicode(text, index))
        if char.isspace():
            segments[-1] += char
            continue
        obj = raw.FPDFText_GetTextObject(text, index)
        data = geometry.text_objects.get(cast(obj, c_void_p).value)
        if data:
            order, crop, rectangular = data
            x, y, right, top = text.get_charbox(index)
            inside = min(crop[2], right) > max(crop[0], x) and min(crop[3], top) > max(crop[1], y)
            if crop != geometry.crop:
                inside = x >= crop[0] and y >= crop[1] and right <= crop[2] and top <= crop[3] and right > x and top > y
            covered = any(later > order and left <= x + .5 and bottom <= y + .5
                          and end >= right - .5 and ceiling >= top - .5
                          for later, (left, bottom, end, ceiling) in geometry.images)
            if rectangular and inside and not covered and raw.FPDFTextObj_GetTextRenderMode(obj) in (0, 1, 2, 4, 5, 6):
                assert raw.FPDFText_HasUnicodeMapError(text, index) == 0 and raw.FPDFText_IsGenerated(text, index) == 0
                segments[-1] += char
                continue
        omitted = True
        if segments[-1]:
            segments.append("")
    if not omitted:
        segments = [text.get_text_bounded(errors="strict")]
    segments[0] = segments[0].lstrip()
    segments[-1] = segments[-1].rstrip()
    return [part.replace("\r\n", "\n").replace("\r", "\n") for part in segments if part]


class DiscoveryWindows:
    """Match each discovery request to its place in the independently read native text, by its content.

    Windows are in flight together (SPEC-072), so a request can arrive before an earlier window's: the rows of a
    request are found in `native` wherever they lie, and a place is taken once. A request whose rows do not lie
    in `native`, or whose place was taken, is refused. Safe to call from several threads."""

    def __init__(self, native):
        self.native = native
        self.lock = threading.Lock()
        self.taken = {}  # start offset in `native` -> length

    def match(self, rows):
        """The start offset of every candidate of the request, keyed by candidate number from 1."""
        text = "".join(row["text"] for row in rows)
        with self.lock:
            at = self.native.find(text)
            while at >= 0 and at in self.taken:
                at = self.native.find(text, at + 1)
            assert at >= 0 and text, "window text not found in the native layer, or already requested"
            self.taken[at] = len(text)
        starts, position = {}, at
        for index, row in enumerate(rows, 1):
            starts[index] = position
            position += len(row["text"])
        return starts

    def complete(self):
        """True when the windows seen tile the whole native text in order, each character once."""
        end = 0
        for at, length in sorted(self.taken.items()):
            if at != end:
                return False
            end = at + length
        return end == len(self.native)


class LiveAudit:
    """Checks the selected fixture, whose visible native layer is independently readable with PDFium."""

    def __init__(self, work):
        import pypdfium2
        from memory_os.converters.pdf_text import _png

        source = Path(os.environ["MDFY_PROBE_SOURCE"])
        self.digest = sha256(source.read_bytes()).hexdigest()
        assert self.digest == os.environ["MDFY_PROBE_DIGEST"]
        self.work = work
        self.report = work / "outbound.json"
        self.allowed = list(map(int, os.environ["MDFY_PROBE_PAGES"].split(",")))
        self.page_digests = []
        self.pages = []
        with pypdfium2.PdfDocument(source) as document:
            for ordinal in range(1, len(document) + 1):
                page = document[ordinal - 1]
                try:
                    self.pages.extend(native_segments(page))
                    if ordinal in self.allowed:
                        image, _, _ = _png(page, ordinal)
                        self.page_digests.append(sha256(image).digest())
                finally:
                    page.close()
        self.native = "\n\n".join(text for text in self.pages if text)
        self.windows = DiscoveryWindows(self.native)
        self.lock = threading.Lock()
        self.discovered = []
        self.image_calls = self.discovery_calls = self.synthesis_calls = self.refused = 0

    def record(self):
        counts = dict(image_calls=self.image_calls, discovery_calls=self.discovery_calls,
                      synthesis_calls=self.synthesis_calls, refused=self.refused)
        pending = self.report.with_suffix(".partial")
        pending.write_text(json.dumps(counts))
        pending.replace(self.report)

    def base_body(self):
        db = self.work / "isolated/data/mdfy-pipeline/door.sqlite3"
        with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as conn:
            row, = conn.execute("SELECT note FROM items WHERE sha256 = ?", (self.digest,))
        base = json.loads(row[0])
        body = base["markdown"].split("\n---\n\n", 1)[1]
        digest = sha256(base["markdown"].encode()).hexdigest()
        assert digest == base["sha256"]
        (self.work / "convert-digests.json").write_text(json.dumps({
            "note": digest, "body": sha256(body.encode()).hexdigest(),
        }))
        return body

    def expect_catalog(self):
        """Reconstruct exact reduction records from actual discovery replies and independent page offsets."""
        assert self.windows.complete()
        body = self.base_body()
        spans = []
        stream_offset = body_offset = 0
        for page in self.pages:
            if not page:
                continue
            at = body.index(page, body_offset)
            spans.append((stream_offset, stream_offset + len(page), at, at + len(page)))
            stream_offset += len(page) + 2
            body_offset = at + len(page)
        nonce = 0
        while f"mdfy-smap-{nonce}-" in body:
            nonce += 1
        cuts = [0]
        self.discovered.sort(key=lambda found: found[0])  # the windows' answers arrive in any order
        for position, _ in self.discovered[1:]:
            physical = next(at + position - start for start, end, at, _ in spans if start <= position < end)
            cuts.append(physical)
        cuts.append(len(body))
        entries = []
        for index, ((_, section), left, right) in enumerate(zip(self.discovered, cuts, cuts[1:]), 1):
            eligible = sum(len(body[max(left, a):min(right, b)].encode()) for _, _, a, b in spans
                           if max(left, a) < min(right, b))
            entries.append(dict(id=f"mdfy-smap-{nonce}-{index}", title=section["title"],
                                summary=section["summary"], keywords=section["keywords"], eligible_bytes=eligible,
                                local_bytes=len(body[left:right].encode()) - eligible))
        return entries

    def before(self, packet):
        payload = packet["payload"]
        assert packet["endpoint"] == "https://api.openai.com/v1"
        assert payload["model"] == os.environ["MDFY_PROBE_MODEL"]
        messages = payload["messages"]
        assert [msg["role"] for msg in messages] == ["system", "user"]
        user = messages[1]["content"]
        if isinstance(user, list):
            assert len(user) == 2 and user[1]["type"] == "image_url"
            assert self.image_calls < len(self.page_digests)
            uri = user[1]["image_url"]["url"]
            prefix = "data:image/png;base64,"
            assert uri.startswith(prefix)
            assert sha256(base64.b64decode(uri[len(prefix):], validate=True)).digest() == self.page_digests[self.image_calls]
            self.image_calls += 1
            return None
        records = [json.loads(line) for line in user.splitlines()]
        assert records and self.image_calls == len(self.allowed)
        if "candidate" in records[0]:
            for index, row in enumerate(records, 1):
                assert set(row) in ({"candidate", "text"}, {"candidate", "text", "keyword_options"})
                assert row["candidate"] == index
                assert all(isinstance(term, str) and term and not any(c in term for c in "\n\r\t")
                           and term in row["text"] for term in row.get("keyword_options", []))
            starts = self.windows.match(records)  # by content: the windows are in flight together
            with self.lock:
                self.discovery_calls += 1
            return starts
        # The two live fixtures fit a single synthesis request. Larger reductions use the fictional AC-2 probe.
        assert records == self.expect_catalog()
        with self.lock:
            self.synthesis_calls += 1
        return None

    def after(self, completed, starts):
        if starts is not None:
            envelope = json.loads(completed.stdout)
            if "content" in envelope:
                answer = json.loads(envelope["content"])
                with self.lock:
                    self.discovered.extend((starts[s["start"]], s) for s in answer["sections"])
        with self.lock:
            self.record()


def install():
    ordinary_run = subprocess.run
    audit = None
    creation = threading.Lock()  # requests of windows in flight together reach `observed` from several threads

    def observed(argv, *args, **kwargs):
        nonlocal audit
        if not isinstance(argv, (tuple, list)) or not argv or Path(argv[-1]).name != "model_transport.py":
            return ordinary_run(argv, *args, **kwargs)
        work = Path(os.environ["MDFY_PROBE_WORK"])
        try:
            with creation:
                if audit is None:
                    audit = LiveAudit(work)
            starts = audit.before(json.loads(kwargs["input"]))
        except Exception:
            if audit:
                with audit.lock:
                    audit.refused += 1
                    audit.record()
            raise RuntimeError("isolated egress audit refused request") from None
        completed = ordinary_run(argv, *args, **kwargs)
        audit.after(completed, starts)
        return completed

    subprocess.run = observed
