"""Read one verified original from stdin. No paths, plug-ins, model calls or persisted previews."""

from base64 import b64encode
from html import unescape
from io import BytesIO
import json
from math import ceil, floor, isfinite
import re
import subprocess
import sys
import tempfile
import unicodedata
import wave
from xml.etree import ElementTree
from zipfile import ZipFile


# This worker starts in isolation. Match the server's verified input cap
# (ReadFile.largest) and the PDFium converter's page and text budgets.
MAX_INPUT_BYTES = 10_000_000
MAX_PDF_PAGES = 2_000
MAX_PDF_CHARACTERS = 2_000_000
MAX_PAGE_CHARACTERS = 100_000
MAX_REGION_PAGES = 16


def fallback(reason):
    return {"kind": "passage", "reason": reason}


def tokens(text):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text).casefold())


def positions(haystack, needle):
    if not needle:
        return
    for i in range(len(haystack) - len(needle) + 1):
        if haystack[i] == needle[0] and haystack[i:i + len(needle)] == needle:
            yield i


def contains(words, fragment):
    return next(positions(words, fragment), None) is not None


def matches_any(words, needles):
    return any(contains(words, needle) for needle in needles)


def numbers(words):
    return {w for w in words if any(c.isdigit() for c in w)}


# An explicit source locator describes where the assertion was read.
# Interpret the relation in the statement, never the label's wording,
# position among citations, length or presence of a number.
LOCATOR = re.compile(
    r"\b(?:under|in|heading|title|section|chapter|appendix|subsection|document|file|"
    r"в|из|под|раздел(?:а|е|ом)?|подраздел(?:а|е|ом)?|глав[аеы]|"
    r"заголов(?:ок|ка|ком|ке)|названи[ея]|приложени[иея]|документ(?:а|е)?|файл(?:а|е)?)"
    r"(?:\s+(?:entitled|titled|named|под названием))?\s*[:—-]?\s*$", re.I)
INTRODUCES_QUOTE = re.compile(
    r"\s*(?:says|states|reads|reports|lists|сообщает|гласит|указывает|содержит)?"
    r"\s*:\s*[«“„\"‘]", re.I)
QUOTATION = re.compile(r'"([^"]+)"|“([^”]+)”|«([^»]+)»|„([^“”]+)[“”]|‘([^’]+)’')


# Kazakh may mark the location *after* the quoted name. Match the
# locative/ablative case of a following noun (including its possessive
# forms), or a suffix attached to the closing mark. A free particle
# such as да or де between coordinated clauses is not a case suffix.
CASE_ENDING = r"(?:[дт][ае](?:ғы|гі)?|[дтн][ае]н)"
POSTPOSED_LOCATION = re.compile(
    rf"^\s*(?:[-‐‑]{CASE_ENDING}|"
    rf"(?:(?:атты|деген|деп аталатын)\s+)?[а-яёәғқңөұүһі]{{2,}}{CASE_ENDING}|"
    r"бойынша)\b", re.I)


COORDINATED = re.compile(
    r"\s*(?:[,;]+|[,;]?\s*(?:and|or|but|и|или|а|және|әрі|немесе|да|де|та|те)\s*[,;]?)\s*", re.I)


def ambiguous_identifier(phrase, neighbor, gap):
    """A bare name and number may be an identifier. Do not infer that
    it is another measurement from an unrelated quoted amount.
    Coordinated assertions must remain independently resolvable.
    """
    if len(phrase) != 2 or not phrase[-1].isdecimal() or COORDINATED.fullmatch(gap):
        return False
    return bool(numbers(neighbor) - numbers(phrase))


def locator_phrases(request):
    claim = request["claim"]
    spans = list(QUOTATION.finditer(claim))
    phrases = [tokens(next(group for group in match.groups() if group)) for match in spans]
    labels = set()
    for index, match in enumerate(spans):
        # Check only the unquoted gaps on either side. A case marker
        # belongs to its own name even when the fact comes first or the
        # source and fact land in separate retrieved passages.
        left = spans[index - 1].end() if index else 0
        right = spans[index + 1].start() if index + 1 < len(spans) else len(claim)
        before = claim[left:match.start()]
        after = claim[match.end():right]
        if (LOCATOR.search(before) or INTRODUCES_QUOTE.match(claim[match.end():])
                or POSTPOSED_LOCATION.match(after)):
            labels.add(index)
    # Resolve explicit locations first. A section number is never an
    # amount competing with the value asserted in its own section.
    ambiguous = set()
    for i in range(len(spans) - 1):
        if i in labels or i + 1 in labels:
            continue
        gap = claim[spans[i].end():spans[i + 1].start()]
        for a, b in ((i, i + 1), (i + 1, i)):
            if ambiguous_identifier(phrases[a], phrases[b], gap):
                ambiguous.add(a)
    return [phrases[i] for i in labels | ambiguous]


def witnesses(request):
    """Use complete local lines, never a character offset into the rendered text.

    A quotation on a different page of the answer has no veto here. A
    quoted label alone doesn't locate a predicate. In particular we need
    the subject on the same line as its number, or the actor along with
    the action. Never break a tie on length or order.
    """
    sent = tokens(request["sent"])
    claim = tokens(request["claim"])
    quoted = [tokens(q) for q in request["quotes"]]
    unquoted = request["claim"]
    for q in request["quotes"]:
        unquoted = unquoted.replace(q, "", 1)
    outside = tokens(unquoted)
    required = numbers(outside)
    labels = locator_phrases(request)
    phrases = [q for q in quoted if q and q not in labels and contains(sent, q)]
    source = unescape(request["source"])
    # A generated picture label is not a witness. Compare
    # complete words on both sides of the rendered/raw boundary.
    lines = []
    for line in source.splitlines():
        if len(lines) > 32:
            return lines
        if re.match(r"^\s*(?:#{1,6}\s|<!--|Visual (?:transcription|description) \(picture \d+\))", line):
            continue
        line = re.sub(r"^\s*\d+[.)]\s+", "", line)
        for piece in re.split(r"(?<=[.!?])\s+(?=[^\W\d_])", line):
            row = tokens(piece)
            if not row or not contains(sent, row) or row in lines:
                continue
            if request.get("inspect"):
                lines.append(row)
                continue
            if not required.issubset(row):
                continue
            # A separate quoted label (including a name in a role
            # claim) cannot establish the rest of the assertion.
            local = [q for q in phrases if contains(row, q)]
            # A partial quoted sentence is not evidence for the missing
            # ending. A complete separate fact remains eligible.
            if row not in local and any(contains(q, row) for q in quoted):
                continue
            if row in quoted and outside and (
                    contains(tokens(request.get("context", "")), row) or
                    request.get("role") and len(quoted) == 1 or
                    len(quoted) == 1 and not numbers(row)):
                continue
            # A statement-level role flag need not describe both
            # citations. A verbatim subject + quantity with a complete
            # local predicate remains independently locatable. A name or
            # bare number can never use this path.
            embedded = [q for q in local if numbers(q) and required.issubset(q)
                        and len(q) >= 3 and not numbers(q[:1])]
            if request.get("role"):
                embedded = [q for q in embedded if len(quoted) > 1 and not numbers(q[:2])]
            if embedded:
                lines.extend(q for q in embedded if q not in lines)
                continue
            if request.get("role"):
                words = re.findall(r"[^\W\d_]+", piece)
                if len(words) < 2 or all(word[0].isupper() for word in words):
                    continue
                # Require the whole actor/action pair, not a prefix
                # (name alone) or suffix (action alone) of a claim.
                if not contains(row, claim) and not (contains(claim, row) and len(row) >= 3):
                    continue
            if contains(row, claim) and (numbers(claim) or not numbers(row) or not quoted):
                lines.append(row)
                continue
            # Another quotation may contain an unrelated quantity.
            # Only the numbers in this clause constrain its evidence.
            if row in local and len(row) >= 2 and not numbers(row) and len(quoted) > 1:
                lines.append(row)
                continue
            if numbers(claim):
                if not required and not any(numbers(q) for q in local):
                    continue
                # The unit following an amount cannot identify its
                # subject. Require an anchored subject before the value.
                first = next(i for i, word in enumerate(row) if numbers([word]))
                start = max(0, first - 3)
                if not first or not contains(claim, row[start:first+1]):
                    continue
                # A smaller value inside a larger one cannot witness it.
                if not numbers(row).issubset(numbers(claim)):
                    continue
            elif len(row) < 2 or not contains(claim, row):
                continue
            lines.append(row)
    return lines


def selected(candidates, choice):
    if not candidates:
        return fallback("no_witness")
    if len(candidates) > 32:
        return fallback("limit")
    if choice is None:
        if len(candidates) == 1:
            return candidates[0]
        return {**fallback("ambiguous"), "choices": candidates}
    if len(candidates) == 1 or not 1 <= choice <= len(candidates):
        return fallback("invalid_choice")
    return candidates[choice - 1]


def document(data, needles, choice):
    with ZipFile(BytesIO(data)) as package:
        part = package.getinfo("word/document.xml")
        if part.file_size > 8_000_000 or sum(x.filename == part.filename for x in package.infolist()) != 1:
            return fallback("limit")
        xml = package.read(part).decode("utf-8-sig")
        if "<!DOCTYPE" in xml or "<!ENTITY" in xml:
            return fallback("invalid_location")
    word = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    body = ElementTree.fromstring(xml).find(word + "body")
    if body is None:
        return fallback("invalid_location")
    paragraphs = []
    for node in body.iter(word + "p"):
        runs = []
        for run in node.iter():
            if run.tag == word + "t":
                runs.append(run.text or "")
            elif run.tag in {word + "tab", word + "br", word + "cr"}:
                runs.append("\t" if run.tag == word + "tab" else "\n")
        paragraphs.append("".join(runs))
    options = [{"kind": "paragraph", "paragraph": n} for n, text in enumerate(paragraphs, 1)
               if matches_any(tokens(text), needles)]
    target = selected(options, choice)
    if target["kind"] == "paragraph":
        i = target["paragraph"] - 1
        if len(paragraphs[i]) > 32_000:
            return fallback("limit")
        target.update(text=paragraphs[i], before=paragraphs[i-1][-800:] if i else "",
                      after=paragraphs[i+1][:800] if i+1 < len(paragraphs) else "")
    return target


def valid_box(b, width, height):
    return (b and b["origin"] == "top_left" and b["unit"] == "pt"
            and abs(b["pageWidth"] - width) < 0.1 and abs(b["pageHeight"] - height) < 0.1
            and 0 <= b["left"] < b["right"] <= width and 0 <= b["top"] < b["bottom"] <= height
            and (b["right"] - b["left"]) * (b["bottom"] - b["top"]) < width * height * 0.9)


def regions(page, number, mapped, needles):
    width, height = page.get_size()
    if not (isfinite(width) and isfinite(height) and 0 < width <= 14400 and 0 < height <= 14400):
        return []
    boxes = []
    # For native text, use the original glyphs and PDFium's bottom-left page coordinates.
    layer = page.get_textpage()
    try:
        count = layer.count_chars()
        if count > MAX_PAGE_CHARACTERS:
            return []
        text = layer.get_text_range(0, count, errors="replace") if count else ""
        if text.strip() and len(text) == count and page.get_rotation() == 0:
            words = list(re.finditer(r"[^\W_]+", text))
            values = [unicodedata.normalize("NFC", w.group()).casefold() for w in words]
            x, _, _, y = page.get_bbox()
            for at, needle in ((i, span) for span in needles for i in positions(values, span)):
                first, stop = words[at].start(), words[at + len(needle) - 1].end()
                # Matching uses words. The crop also needs the adjacent printed
                # delimiters and sentence ending, measured in the original font.
                while first and (unicodedata.category(text[first-1]) in {"Ps", "Pi"}
                                 or text[first-1] in {"'", '"'}):
                    first -= 1
                while stop < count and unicodedata.category(text[stop]) in {"Pe", "Pf", "Po", "Pd", "Pc"}:
                    stop += 1
                glyphs = [layer.get_charbox(i) for i in range(first, stop) if not text[i].isspace()]
                bounds = {"origin": "top_left", "unit": "pt", "pageWidth": width, "pageHeight": height,
                          "left": max(0, min(a[0] for a in glyphs) - x - 2),
                          "right": min(width, max(a[2] for a in glyphs) - x + 2),
                          "top": max(0, y - max(a[3] for a in glyphs) - 2),
                          "bottom": min(height, y - min(a[1] for a in glyphs) + 2)}
                if valid_box(bounds, width, height):
                    boxes.append(bounds)
                if len(boxes) > 32:
                    break
    finally:
        layer.close()
    if boxes:
        return boxes
    for item in mapped:
        b = item.get("bbox")
        if item["number"] == number and not valid_box(b, width, height):
            return []
        if item["number"] == number and valid_box(b, width, height) and b not in boxes:
            boxes.append(b)
    return boxes


def page_locations(request, needles):
    # The range in the original note body and the rendered excerpt need not
    # be equal. Only a range that slices the actual source can select a page.
    source = request["source"].encode()
    extent = request.get("sourceRange")
    if not extent or extent["offset"] < 0 or extent["bytes"] != len(source):
        return []
    matched = []
    for item in request.get("locations", []):
        if item["kind"] != "page":
            continue
        location = item["sourceRange"]
        start = location["offset"] - extent["offset"]
        end = start + location["bytes"]
        if 0 <= start < end <= len(source) and matches_any(tokens(unescape(source[start:end].decode())), needles):
            matched.append(item)
    return matched


def matching_pages(doc, numbers, needles):
    # A plain PDFium note may have no page map. Read only the native text
    # layer here. Complete the bounded pass before trusting any one hit.
    if len(numbers) > MAX_PDF_PAGES:
        return None
    remaining = MAX_PDF_CHARACTERS
    matches = []
    for number in numbers:
        page = doc[number - 1]
        try:
            layer = page.get_textpage()
            try:
                count = layer.count_chars()
                if not 0 <= count <= min(remaining, MAX_PAGE_CHARACTERS):
                    return None
                remaining -= count
                if not count:
                    continue
                text = layer.get_text_range(0, count, errors="replace")
                if matches_any(tokens(text), needles):
                    matches.append(number)
                    if len(matches) > MAX_REGION_PAGES:
                        return None
            finally:
                layer.close()
        finally:
            page.close()
    return matches


def pdf(data, request, needles, choice):
    import pypdfium2 as pdfium
    with pdfium.PdfDocument(data) as doc:
        span = request.get("page") or {"first": 1, "last": len(doc)}
        first, last = span["first"], span["last"]
        if not 1 <= first <= last <= len(doc):
            return fallback("invalid_location")
        mapped = page_locations(request, needles)
        if mapped:
            numbers = sorted({item["number"] for item in mapped})
            if numbers[0] < first or numbers[-1] > last:
                return fallback("invalid_location")
        else:
            numbers = range(first, last + 1)
        narrowed = bool(mapped) or len(numbers) > MAX_REGION_PAGES
        if len(numbers) > MAX_REGION_PAGES:
            if mapped:
                return fallback("limit")
            numbers = matching_pages(doc, numbers, needles)
            if numbers is None:
                return fallback("limit")
        options = []
        for n in numbers:
            page = doc[n - 1]
            try:
                boxes = regions(page, n, mapped, needles)
                if narrowed and not boxes:
                    # A second candidate with no drawable region cannot
                    # silently turn another candidate into a unique hit.
                    return fallback("missing_geometry")
                options.extend({"kind": "page", "number": n, "bbox": b} for b in boxes)
            finally:
                page.close()
        if not options:
            if not mapped and request.get("distinguishOriginal"):
                # Keep the absence of a matching native text run separate
                # from a matching scan block without verified geometry.
                if not request.get("locations") and matching_pages(doc, range(first, last+1), needles) == []:
                    return fallback("no_original_match")
            return fallback("missing_geometry")
        target = selected(options, choice)
        if target["kind"] != "page":
            return target
        page = doc[target["number"] - 1]
        b = target["bbox"]
        scale = min(2.5, 2800 / max(page.get_size()))
        bitmap = page.render(scale=scale)
        try:
            image = bitmap.to_pil()
            crop = image.crop((floor(scale*b["left"]), floor(scale*b["top"]),
                               ceil(scale*b["right"]), ceil(scale*b["bottom"])))
            png = BytesIO()
            crop.save(png, "PNG")
            if png.tell() > 3_750_000 or crop.convert("L").getextrema()[0] == crop.convert("L").getextrema()[1]:
                return fallback("render_failed")
            target.update(data=b64encode(png.getvalue()).decode())
            return target
        finally:
            bitmap.close()
            page.close()


def audio(data, request):
    start, end = request["startMs"], request["endMs"]
    if not 0 <= start < end <= 7_200_000 or end - start > 120_000:
        return fallback("invalid_location")
    if len(data) > MAX_INPUT_BYTES:
        return fallback("limit")
    requested_start, requested_end = start, end
    expanded = request.get("context") is True
    if expanded:
        if type(request.get("audioStream")) is not int or request["audioStream"] < 0:
            return fallback("invalid_location")
        start, end = max(0, start - 1000), min(7_200_000, end + 1000)
        if end - start > 120_000:
            return fallback("limit")
    samples = (end - start) * 16
    # Accept only audio/video containers from the speech reader. No playlist or file access.
    stream = request.get("audioStream")
    track = ["-map", f"0:{stream}"] if type(stream) is int and stream >= 0 else []
    args = ["ffmpeg", "-v", "error", *(["-xerror"] if expanded else []), "-nostdin", "-protocol_whitelist", "fd",
            "-format_whitelist", "wav,ogg,mp3,aac,flac,mov,matroska,webm",
            "-fd", "0", "-i", "fd:", *track, "-ss", str(start / 1000), "-t", str((end-start)/1000),
            "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"]
    # Even a trailing MP4 index is reachable through this anonymous regular
    # file. Only stdin is passed to the demuxer. No file or network protocol.
    with tempfile.TemporaryFile() as source:
        source.write(data)
        source.seek(0)
        pcm = subprocess.run(args, stdin=source, check=True, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=5).stdout
    if expanded and len(pcm) < samples * 2:
        # Use only complete milliseconds decoded on the selected stream.
        end = start + len(pcm) // 32
        if end < requested_end:
            return fallback("invalid_location")
        samples = (end - start) * 16
        pcm = pcm[:samples * 2]
    if len(pcm) != samples * 2:
        return fallback("invalid_location")
    metadata = {"mode": "context" if expanded else "exact", "sampleCount": samples,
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


def frame(data, request, needles, choice):
    from PIL import Image, ImageOps
    with Image.open(BytesIO(data), formats=("PNG", "JPEG", "TIFF", "GIF", "WEBP", "BMP")) as image:
        count = getattr(image, "n_frames", 1)
        if count > 128 or image.width * image.height * count > 60_000_000:
            return fallback("limit")
        sources = request.get("frames") or []
        if any(not 1 <= part["number"] <= count for part in sources):
            return fallback("invalid_location")
        options = [{"kind": "frame", "number": part["number"]} for part in sources
                   if matches_any(tokens(unescape(part["text"])), needles)]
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
    needles = witnesses(request)
    if len(needles) > 32:
        return fallback("limit")
    if not needles:
        return fallback("no_witness")
    if request["kind"] == "text":
        # Server verified the entire source against the original. Return
        # only complete, locally witnessed sent sentences. A second match
        # is a reason to stay at the passage, never to choose the first.
        sentences = [part for line in request["sent"].splitlines()
                     for part in re.split(r"(?<=[.!?])\s+(?=[^\W\d_])", line)
                     if matches_any(tokens(part), needles)]
        if len(sentences) != 1:
            return fallback("ambiguous" if sentences else "no_witness")
        return {"kind": "text", "text": sentences[0]}
    if request["kind"] == "image":
        result = frame(data, request, needles, request.get("choice"))
    elif request["kind"] == "docx":
        result = document(data, needles, request.get("choice"))
    else:
        result = pdf(data, request, needles, request.get("choice"))
    if result.get("reason") == "no_witness" and request.get("distinguishOriginal"):
        return fallback("no_original_match")
    return result


if __name__ == "__main__":
    try:
        header = json.loads(sys.stdin.buffer.readline(2_000_000))
        data = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
        result = fallback("limit") if len(data) > MAX_INPUT_BYTES else preview(header, data)
    except Exception:
        result = fallback("render_failed")
    print(json.dumps(result, allow_nan=False))
