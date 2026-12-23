"""Read one verified original from stdin. No paths, plug-ins, model calls or persisted previews.

A citation lands where its own passage says (SPEC-325, B5): from the cited passage's source span, never from another passage or file,
and never by a word list of any language."""

from base64 import b64encode
from html import unescape
from io import BytesIO
import json
from math import ceil, floor, isfinite
import os
import re
import signal
import subprocess
import sys
import unicodedata
import wave
from xml.etree import ElementTree
from zipfile import ZipFile


# This worker starts in isolation. The original is the server's verified descriptor 3, read-only; its size decides nothing here:
# the bounds below (pages, pixels, frames, characters, seconds) are what decide the memory (SPEC-328, B1 and B2).
ORIGINAL_FD = 3
MAX_PDF_PAGES = 2_000
MAX_PDF_CHARACTERS = 2_000_000
MAX_PAGE_CHARACTERS = 100_000
MAX_REGION_PAGES = 16


def fallback(reason):
    return {"kind": "passage", "reason": reason}


def norm(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", unescape(text))).strip()


def tokens(text):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text).casefold())


def positions(haystack, needle):
    if not needle:
        return
    for i in range(len(haystack) - len(needle) + 1):
        if haystack[i] == needle[0] and haystack[i:i + len(needle)] == needle:
            yield i


# -- the content lines of a passage and the choice among them (B5, steps 1 and 2) --------------------------------------------

# A line the converter generated or that only structures the note is not content: a heading, a picture, a comment, an alignment
# label and a picture label (the converter's own markers), an empty emphasis line.
STRUCTURE = re.compile(r"^\s*(?:#{1,6}\s|!\[|<!--|Uncertain alignment|Visual (?:transcription|description)|_\s*$)")
# A picture whose image was left out of the note is a line of words, not a link: the module that writes the words says what it is.
# This file runs alone, so it loads that module by its path.
def beside(*path):
    return __import__("runpy").run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), *path))


NOT_KEPT_LINE = beside("picture_labels.py")["NOT_KEPT_LINE"]


def is_structure(line):
    return bool(STRUCTURE.match(line) or NOT_KEPT_LINE.match(line))


SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[^\W\d_])")
SHORT_WORDS = 3


# The converter's own label of a scan's second reading: what follows it is the raw alignment of the same page, not new content.
SECOND_READING = re.compile(r"^\s*Uncertain alignment")


def content_lines(source):
    """The sentences of the passage's source span as (byte start, byte end, text), without structure lines.

    A scan's second reading is the one case where a sentence is dropped: after the converter's `Uncertain alignment` label, a
    sentence that only wraps an earlier one (it ends with that sentence, at a word boundary) is the same text read again. Nothing
    is dropped from an ordinary file, and never a sentence that comes before the label."""
    out, at, after = [], 0, False
    for line in source.split("\n"):
        length = len(line.encode())
        if SECOND_READING.match(line):
            after = True
        elif line.strip() and not is_structure(line):
            pos = 0
            for piece in SENTENCE_END.split(line):
                offset = line.find(piece, pos)
                pos = offset + len(piece)
                start = at + len(line[:offset].encode())
                text = piece.strip()
                if text:
                    out.append((start, start + len(piece.encode()), text, after))
        at += length + 1
    forms = [(norm(text), later) for _, _, text, later in out]

    def repeats(form, later):
        return later and any(not earlier and other != form and form.endswith(other) and not form[-len(other) - 1].isalnum()
                             for other, earlier in forms)

    return [row[:3] for row, (form, later) in zip(out, forms) if not repeats(form, later)]


def claim_tokens(text):
    """The digit runs (`15.02` is 15 and 2) and the first five code points of every letter run of three or more letters: no month,
    no number word, no stem table of any language."""
    form = unicodedata.normalize("NFC", text).casefold()
    return ({"#" + str(int(run)) for run in re.findall(r"\d+", form)}
            | {run[:5] for run in re.findall(r"[^\W\d_]{3,}", form)})


def is_short(text):
    return len(re.findall(r"[^\W_]+", text)) <= SHORT_WORDS and not re.search(r"\d", text)


def choose(lines, claim):
    """(the chosen line or None, why): `single`, `unique` (at least two shared tokens, ahead of the next line by at least one, and not a
    short line), else `tie`, `short_line` or `no_overlap`, which land at passage precision."""
    if len(lines) == 1:
        return lines[0], "single"
    want = claim_tokens(claim)
    words = {token for token in want if not token.startswith("#")}
    # digits alone (a shared date) are not evidence that a line says the claim: a claim with letters is matched only among the lines
    # that share a letter token with it
    scores = sorted(((len(want & tokens), index) for index, (_, _, text) in enumerate(lines)
                     for tokens in [claim_tokens(text)] if not words or words & tokens), reverse=True)
    if not scores or scores[0][0] < 2:
        return None, "no_overlap"
    best, index = scores[0]
    if len(scores) > 1 and best - scores[1][0] < 1:
        return None, "tie"
    if is_short(lines[index][2]):
        return None, "short_line"
    return lines[index], "unique"


def selected(candidates, choice):
    if not candidates:
        return fallback("no_location")
    if len(candidates) > 32:
        return fallback("limit")
    if choice is None:
        if len(candidates) == 1:
            return candidates[0]
        return {**fallback("ambiguous"), "choices": candidates}
    if len(candidates) == 1 or not 1 <= choice <= len(candidates):
        return fallback("invalid_choice")
    return candidates[choice - 1]


def stamped(target, precision, why, count):
    if "kind" in target and target["kind"] != "passage":
        target.update(precision=precision, lineChoice=why, contentLines=count)
    elif target.get("choices"):
        target.update(lineChoice=why, contentLines=count)
    return target


def word_part(package, name):
    """The root of a part of a Word file; None when it is absent, too big, there twice or declares a document type."""
    found = [x for x in package.infolist() if x.filename == name]
    if len(found) != 1 or found[0].file_size > 8_000_000:
        return None
    xml = package.read(found[0]).decode("utf-8-sig")
    return None if "<!DOCTYPE" in xml or "<!ENTITY" in xml else ElementTree.fromstring(xml)


def paragraphs_of(data):
    """The paragraphs of the original as Word shows them, `(number, text)`: the rules that wrote the numbers into the note (SPEC-337)
    count them here too. Its foot and end notes follow, as in the note."""
    word = beside("converters", "docx_numbers.py")
    with ZipFile(data) as package:
        root = word_part(package, "word/document.xml")
        body = root.find(word["W"] + "body") if root is not None else None
        if body is None:
            return None
        rows, found, marks = [(p, "", None) for p, _ in word["paragraphs"](body)], [], {}
        try:
            rows = word["numbers"](body, word_part(package, "word/numbering.xml"), word_part(package, "word/styles.xml"))[0]
            found, marks = word["notes"](body, {kind: word_part(package, f"word/{kind}s.xml") for kind in ("footnote", "endnote")})
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, ElementTree.ParseError):
            pass                # a damaged list or note costs the numbers, not the place
    said = [(number, word["own_text"](p, marks)) for p, number, _ in rows]
    for mark, note in found:
        said += [("" if n else mark, word["own_text"](p)) for n, (p, _) in enumerate(word["paragraphs"](note))]
    return [(number, text.replace(word["MATH_BREAK"], " ")) for number, text in said]


HEADING = re.compile(r"^\s*#{1,6}\s+")


def word_lines(source):
    """The lines of a Word file's note are the paragraphs of the file, its headings too, and a cell holds one or more of them."""
    pieces = [re.sub(r"</?(?:table|tr|t[dh])\b[^>]*>", " ", piece) for line in source.split("\n") if not is_structure(HEADING.sub("", line))
              for piece in re.split(r"<br\s*/?>|</t[dh]>", line)]
    return [(0, 0, piece.strip()) for piece in pieces if words(piece)]


def words(text):
    """What a line of the note and a paragraph of the original share: words, without list marks, escapes and raised digits."""
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", unescape(text)).casefold()))


def paragraph_target(paragraphs, first, last, precision):
    i = first - 1
    text = "\n".join(paragraphs[i:last])
    if len(text) > 32_000:
        return fallback("limit")
    target = {"kind": "paragraph", "paragraph": first, "text": text, "before": paragraphs[i - 1][-800:] if i else "",
              "after": paragraphs[last][:800] if last < len(paragraphs) else ""}
    if last > first:
        target["last"] = last
    return target


def document(data, request, lines, chosen, choice):
    paragraphs = paragraphs_of(data)
    if paragraphs is None:
        return fallback("invalid_location"), "passage"
    forms = [(words(text), words(f"{number} {text}")) for number, text in paragraphs]
    paragraphs = [f"{number} {text}".strip() for number, text in paragraphs]

    def hits(text):
        want = words(text)
        exact = [n for n, form in enumerate(forms, 1) if want == form[1]] or [n for n, form in enumerate(forms, 1) if want == form[0]]
        exact = exact or [n for n, form in enumerate(forms, 1) if want and f" {want} " in f" {form[1]} "]
        return exact or [n for n, form in enumerate(forms, 1) if want and want in form[0]]    # a note made before may cut a word

    if chosen is not None:
        found = hits(chosen[2])
        options = [{"kind": "paragraph", "paragraph": n} for n in found]
        target = selected(options, choice)
        if target["kind"] == "paragraph":
            target = paragraph_target(paragraphs, target["paragraph"], target["paragraph"], "line")
        return target, "line"
    per_line = [found for _, _, text in lines for found in [hits(text)] if found or not HEADING.match(text)]    # a note made before
    # the numbers were read may show a heading with another number
    if not per_line or any(not found for found in per_line):
        return fallback("no_location"), "passage"
    for found in per_line:
        if len(found) > 1:
            return selected([{"kind": "paragraph", "paragraph": n} for n in found], choice), "passage"
    first, last = min(f[0] for f in per_line), max(f[0] for f in per_line)
    if last - first > 64:
        return fallback("limit"), "passage"
    return paragraph_target(paragraphs, first, last, "passage"), "passage"


def valid_box(b, width, height):
    return (b and b["origin"] == "top_left" and b["unit"] == "pt"
            and abs(b["pageWidth"] - width) < 0.1 and abs(b["pageHeight"] - height) < 0.1
            and 0 <= b["left"] < b["right"] <= width and 0 <= b["top"] < b["bottom"] <= height
            and (b["right"] - b["left"]) * (b["bottom"] - b["top"]) < width * height * 0.9)


def native_boxes(page, needle):
    """The boxes of the word run `needle` on the page's native text layer (PDFium's glyphs, in top-left points)."""
    width, height = page.get_size()
    if not (isfinite(width) and isfinite(height) and 0 < width <= 14400 and 0 < height <= 14400) or not needle:
        return []
    boxes = []
    layer = page.get_textpage()
    try:
        count = layer.count_chars()
        if not count or count > MAX_PAGE_CHARACTERS:
            return []
        text = layer.get_text_range(0, count, errors="replace")
        if not text.strip() or len(text) != count or page.get_rotation() != 0:
            return []
        words = list(re.finditer(r"[^\W_]+", text))
        values = [unicodedata.normalize("NFC", w.group()).casefold() for w in words]
        x, _, _, y = page.get_bbox()
        for at in positions(values, needle):
            first, stop = words[at].start(), words[at + len(needle) - 1].end()
            glyphs = [layer.get_charbox(i) for i in range(first, stop) if not text[i].isspace()]
            bounds = {"origin": "top_left", "unit": "pt", "pageWidth": width, "pageHeight": height,
                      "left": max(0, min(a[0] for a in glyphs) - x - 2), "right": min(width, max(a[2] for a in glyphs) - x + 2),
                      "top": max(0, y - max(a[3] for a in glyphs) - 2), "bottom": min(height, y - min(a[1] for a in glyphs) + 2)}
            if valid_box(bounds, width, height):
                boxes.append(bounds)
            if len(boxes) > 32:
                break
    finally:
        layer.close()
    return boxes


def located(request, start, end):
    """The conversion's own locations (page and box) that hold bytes `start..end` of the passage's source span; only a range that
    slices the actual source counts."""
    extent = request.get("sourceRange")
    if not extent or extent["offset"] < 0 or extent["bytes"] != len(request["source"].encode()):
        return []
    out = []
    for item in request.get("locations", []):
        if item.get("kind") != "page" or not item.get("bbox"):
            continue
        at = item["sourceRange"]["offset"] - extent["offset"]
        if 0 <= at <= start and end <= at + item["sourceRange"]["bytes"]:
            b = item["bbox"]
            if valid_box(b, b["pageWidth"], b["pageHeight"]):
                out.append({"kind": "page", "number": item["number"], "bbox": b})
    return out


def union(boxes):
    first = boxes[0]
    return {**first, "left": min(b["left"] for b in boxes), "top": min(b["top"] for b in boxes),
            "right": max(b["right"] for b in boxes), "bottom": max(b["bottom"] for b in boxes)}


def whole_page(doc, number):
    page = doc[number - 1]
    try:
        width, height = page.get_size()
        return {"kind": "page", "number": number, "bbox": {"origin": "top_left", "unit": "pt", "left": 0, "top": 0, "right": width,
                                                          "bottom": height, "pageWidth": width, "pageHeight": height}}
    finally:
        page.close()


def line_options(doc, request, line, numbers):
    """Where one content line is: the conversion's location inside the passage's range, else the native text layer of the pages."""
    start, end, text = line
    mapped = located(request, start, end)
    if mapped:
        return mapped
    needle = tokens(text)
    options = []
    for n in numbers:
        page = doc[n - 1]
        try:
            options.extend({"kind": "page", "number": n, "bbox": b} for b in native_boxes(page, needle))
        finally:
            page.close()
        if len(options) > 32:
            break
    return options


def pdf(data, request, lines, chosen, choice):
    import pypdfium2 as pdfium
    with pdfium.PdfDocument(data) as doc:      # an open file: PDFium reads the pages it needs
        span = request.get("page") or {"first": 1, "last": len(doc)}
        first, last = span["first"], span["last"]
        if not 1 <= first <= last <= len(doc):
            return fallback("invalid_location"), "page"
        numbers = list(range(first, last + 1))
        if len(numbers) > MAX_PDF_PAGES:
            return fallback("limit"), "page"
        if chosen is not None:
            options, precision = line_options(doc, request, chosen, numbers), "line"
        else:
            rows = [line_options(doc, request, line, numbers) for line in lines]
            found = [o for row in rows for o in row[:1] if len(row) == 1]
            ambiguous = [row for row in rows if len(row) > 1]
            if ambiguous:
                options = ambiguous[0]
            else:
                by_page = {}
                for o in found:
                    by_page.setdefault(o["number"], []).append(o["bbox"])
                options = [{"kind": "page", "number": n, "bbox": union(boxes)} for n, boxes in sorted(by_page.items())]
            precision = "passage"
        if not options:
            # No geometry at all: open the page, unmarked, when one page holds the passage; offer the pages when several do.
            options, precision = [whole_page(doc, n) for n in numbers[:33]], "page"
            if len(numbers) > 32:
                return fallback("limit"), precision
        target = selected(options, choice)
        if target["kind"] != "page":
            return target, precision
        page = doc[target["number"] - 1]
        b = target["bbox"]
        scale = min(2.5, 2800 / max(page.get_size()))
        bitmap = page.render(scale=scale)
        try:
            image = bitmap.to_pil()
            crop = image.crop((floor(scale*b["left"]), floor(scale*b["top"]), ceil(scale*b["right"]), ceil(scale*b["bottom"])))
            png = BytesIO()
            crop.save(png, "PNG")
            flat = crop.convert("L").getextrema()
            if png.tell() > 3_750_000 or (precision != "page" and flat[0] == flat[1]):
                return fallback("render_failed"), precision
            target.update(data=b64encode(png.getvalue()).decode())
            return target, precision
        finally:
            bitmap.close()
            page.close()


SETTLE_MS = 10_000          # a seek lands this long before the clip, so the decoder has settled when the clip begins
EXTRA_MS = 10               # asked of ffmpeg beyond the clip and cut: after a seek in Matroska the count can be a sample short
SEEK_SECONDS, START_SECONDS = 5, 20     # ffmpeg's own bound with a seek, and decoding from the start


def _terminate(number, frame):
    raise SystemExit(128 + number)


def _ffmpeg(args, seconds):
    """Run ffmpeg or ffprobe on descriptor 3 from its first byte. SIGTERM ends this worker and, with `subprocess.run`, the child, but is
    handled only here: in a long C call of PDFium or Pillow the worker stays killable by the default action."""
    os.lseek(ORIGINAL_FD, 0, os.SEEK_SET)
    previous = signal.signal(signal.SIGTERM, _terminate)
    try:
        return subprocess.run(args, stdin=subprocess.DEVNULL, check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              pass_fds=(ORIGINAL_FD,), timeout=seconds).stdout
    finally:
        signal.signal(signal.SIGTERM, previous)


MEDIA = ["-protocol_whitelist", "fd", "-format_whitelist", "wav,ogg,mp3,aac,flac,mov,matroska,webm"]
# The containers whose seek was measured against the transcript's clock (test_citation_large.py) and keep times with the sound. A container
# that is allowed above and not named here is decoded from the start until a test covers it. A WAV is decided by its header (below).
SEEK_CONTAINERS = {"ogg", "mp3", "aac", "flac", "mov", "matroska", "webm"}


def exact_rate(size, sample_rate, samples, bit_rate):
    """Whether a WAV's header rate in bytes is exact for its first packet (B3): `size x 8 x sample rate = samples x bit rate`, in whole
    numbers. Any missing or odd value is not exact."""
    values = (size, sample_rate, samples, bit_rate)
    return all(type(v) is int and v > 0 for v in values) and size * 8 * sample_rate == samples * bit_rate


def _whole(value):
    if type(value) is int:
        return value
    return int(value) if isinstance(value, str) and value.isdigit() else None


def seek_is_exact(stream):
    """Whether a clip may be reached by a seek. Every allowed container other than WAV keeps times with the sound; a WAV keeps none, and
    after a seek ffmpeg works the time out from the header's rate in bytes, so the rule above decides, asked of the first packet of the
    chosen track. In any other case, a missing value included, the answer is no and the clip is decoded from the start."""
    select = str(stream) if type(stream) is int and stream >= 0 else "a:0"
    try:
        out = _ffmpeg(["ffprobe", "-v", "error", *MEDIA, "-select_streams", select, "-read_intervals", "%+#1",
                       "-show_entries", "format=format_name:stream=sample_rate,bit_rate,time_base:packet=size,duration",
                       "-of", "json", "-fd", str(ORIGINAL_FD), "-i", "fd:"], SEEK_SECONDS)
        found = json.loads(out)
        names = str(found.get("format", {}).get("format_name", "")).split(",")
        if "wav" not in names:
            return bool(SEEK_CONTAINERS & set(names))
        track, packet = found["streams"][0], found["packets"][0]
        rate = _whole(track.get("sample_rate"))
        if track.get("time_base") != f"1/{rate}":
            return False
        return exact_rate(_whole(packet.get("size")), rate, _whole(packet.get("duration")), _whole(track.get("bit_rate")))
    except (subprocess.SubprocessError, OSError, ValueError, KeyError, IndexError, AttributeError, TypeError):
        return False


def audio(_source, request):
    start, end = request["startMs"], request["endMs"]
    if not 0 <= start < end <= 7_200_000 or end - start > 120_000:
        return fallback("invalid_location")
    requested_start, requested_end = start, end
    expanded = request.get("context") is True
    if expanded:
        if type(request.get("audioStream")) is not int or request["audioStream"] < 0:
            return fallback("invalid_location")
        start, end = max(0, start - 1000), min(7_200_000, end + 1000)
        if end - start > 120_000:
            return fallback("limit")
    samples = (end - start) * 16
    # Accept only audio/video containers from the speech reader. No playlist or file access: only descriptor 3 is given to the demuxer.
    stream = request.get("audioStream")
    track = ["-map", f"0:{stream}"] if type(stream) is int and stream >= 0 else []
    length = str((end - start + EXTRA_MS) / 1000)
    seek = start > SETTLE_MS and seek_is_exact(stream)
    head = ["ffmpeg", "-v", "error", *(["-xerror"] if expanded else []), "-nostdin", *MEDIA]
    if seek:
        args = [*head, "-ss", str((start - SETTLE_MS) / 1000), "-fd", str(ORIGINAL_FD), "-i", "fd:", *track, "-ss", str(SETTLE_MS / 1000), "-t", length]
    else:
        args = [*head, "-fd", str(ORIGINAL_FD), "-i", "fd:", *track, "-ss", str(start / 1000), "-t", length]
    args += ["-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"]
    pcm = _ffmpeg(args, SEEK_SECONDS if seek else START_SECONDS)[:samples * 2 + 2 * 16 * EXTRA_MS]
    if len(pcm) > samples * 2:
        pcm = pcm[:samples * 2]
    if expanded and len(pcm) < samples * 2:
        # Use only complete milliseconds decoded on the selected stream.
        end = start + len(pcm) // 32
        if end < requested_end:
            return fallback("invalid_location")
        samples = (end - start) * 16
        pcm = pcm[:samples * 2]
    if len(pcm) != samples * 2:
        return fallback("invalid_location")
    metadata = {"mode": "context" if expanded else "exact", "sampleCount": samples, "clipMethod": "seek" if seek else "start",
                "transcriptStartMs": requested_start, "transcriptEndMs": requested_end}
    if type(stream) is int and stream >= 0:
        metadata["audioStream"] = stream
    else:
        metadata["contextUnavailable"] = "unknown_track"
    if not expanded and min(7_200_000, end + 1000) - max(0, start - 1000) > 120_000:
        metadata["contextUnavailable"] = "limit"
    stream = BytesIO()
    with wave.open(stream, "wb") as clip:
        clip.setparams((1, 2, 16000, samples, "NONE", ""))
        clip.writeframes(pcm)
    return {**metadata, "kind": "time", "segment": request["segment"], "startMs": start, "endMs": end,
            "data": b64encode(stream.getvalue()).decode()}


def frame(data, request, lines, chosen, choice):
    from PIL import Image, ImageOps
    with Image.open(data, formats=("PNG", "JPEG", "TIFF", "GIF", "WEBP", "BMP")) as image:
        count = getattr(image, "n_frames", 1)
        if count > 128 or image.width * image.height * count > 60_000_000:
            return fallback("limit")
        sources = request.get("frames") or []
        if any(not 1 <= part["number"] <= count for part in sources):
            return fallback("invalid_location")
        wanted = [chosen] if chosen is not None else lines
        options = [{"kind": "frame", "number": part["number"]} for part in sources
                   if any(norm(text) in norm(part["text"]) for _, _, text in wanted)]
        if not sources and count == 1:
            options = [{"kind": "frame", "number": 1}]
        target = selected(options, choice)
        if target["kind"] != "frame":
            return target
        image.seek(target["number"] - 1)
        if image.width * image.height > 24_000_000:
            return fallback("limit")
        display = ImageOps.exif_transpose(image).convert("RGBA")
        display.thumbnail((2800, 2800))
        display.info.clear()
        png = BytesIO()
        display.save(png, "PNG")
        if png.tell() > 3_750_000:
            return fallback("limit")
        target["data"] = b64encode(png.getvalue()).decode()
        return target


def preview(request, data):
    if request["kind"] == "media":
        return audio(data, request)
    lines = (word_lines if request["kind"] == "docx" else content_lines)(request["source"])
    if not lines:
        return fallback("no_location")
    if len(lines) > 256:
        return fallback("limit")
    chosen, why = choose(lines, request["claim"])
    count = len(lines)
    if request["kind"] == "text":
        # The server verified the whole source against the original: return the chosen sentence, or the passage's span.
        return stamped({"kind": "text", "text": chosen[2] if chosen else request["source"]}, "line" if chosen else "passage", why, count)
    if request["kind"] == "image":
        result = frame(data, request, lines, chosen, request.get("choice"))
        return stamped(result, "page", why, count)
    if request["kind"] == "docx":
        result, precision = document(data, request, lines, chosen, request.get("choice"))
    else:
        result, precision = pdf(data, request, lines, chosen, request.get("choice"))
    return stamped(result, precision, why, count)


def original():
    """The verified original: descriptor 3, read-only, from its first byte. Nothing is copied."""
    os.fstat(ORIGINAL_FD)
    os.lseek(ORIGINAL_FD, 0, os.SEEK_SET)
    return open(ORIGINAL_FD, "rb", closefd=False)


if __name__ == "__main__":
    try:
        header = json.loads(sys.stdin.buffer.readline(2_000_000))
        result = preview(header, None if header["kind"] == "text" else original())
    except Exception:
        result = fallback("render_failed")
    print(json.dumps(result, allow_nan=False))
