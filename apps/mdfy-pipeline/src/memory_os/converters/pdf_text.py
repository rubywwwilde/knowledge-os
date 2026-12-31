"""Read selectable PDF text and route visual pages from a verified in-memory source."""

from collections.abc import Callable
from ctypes import c_double, c_void_p, cast
from dataclasses import dataclass
from math import ceil, isfinite, sqrt
import re
import struct
from threading import Lock
from time import monotonic
from unicodedata import category
import zlib

import pypdfium2
from pypdfium2 import raw

from ..language import language_hint
from ..not_run import note_not_run
from ..page_gate import OUTAGE
from ..provenance import NativePage, assemble_body, native_fragments
from ..visual_evidence import MAX_PAGE_ANSWER, complete_text, validate_visual_answer, validate_visual_shape
from .pdf_geometry import InspectionLimit, area, contains, overlap, page_objects, union_area, visible_paint


READER = "pdfium"
MAX_PAGES = 2_000
MAX_CHARACTERS = 2_000_000
MAX_ELIGIBLE_CHARACTERS = 16_000
MAX_ADDITIONS = 256_000
MAX_PAGE_CALLS = 16
MAX_IMAGE_EDGE = 2_048
MAX_PIXELS = 4_000_000
MAX_PNG_BYTES = 4 * 1024 * 1024
MAX_VISIBILITY_CHECKS = 1_000_000
PageReader = Callable[[int, bytes, str], str | dict]
# Every PDFium call, including handle cleanup, stays under this lock.
_pdfium_lock = Lock()
_HYPHEN_MARKER = re.compile("[\x02\ufffe]")


class PdfReadError(Exception):
    """An anticipated PDF conversion failure with a stable reason code."""

    def __init__(self, reason: str, page: int | None = None, pages: dict[str, int] | None = None):
        super().__init__(reason)
        self.page = page
        self.pages = pages


@dataclass(frozen=True)
class Extracted:
    body: str
    eligible_text: str
    page_count: int
    pages: dict[str, int]
    native_pages: tuple[NativePage, ...]
    visual_answers: dict[int, str]
    spans: list[dict]
    visual_evidence: dict[int, dict]


@dataclass(frozen=True)
class PageLayer:
    body: str
    route: str
    hidden: int
    visible: int
    rasters: int
    vectors: int
    raster_ppm: int
    vector_ppm: int
    reason: str = "none"
    fragments: tuple[tuple[str, bool, bool], ...] = ()


def _visible_text(text, count: int, objects, *,
                  legacy_hyphens: bool) -> tuple[str, int, int, tuple[tuple[str, bool, bool], ...]]:
    modes = {}
    visible = hidden = checks = 0
    units: list[str] = []
    inspected: list[tuple[str, bool, bool]] = []
    hyphens = []
    interrupted = False
    left, right, bottom, top = (c_double() for _ in range(4))
    for index in range(count):
        unit = raw.FPDFText_GetUnicode(text, index)
        char = chr(unit) if 0 < unit <= 0x10ffff else "\ufffd"
        if not legacy_hyphens and unit in (0x02, 0xfffe):
            # PDFium marks a visible line-end hyphen when joining the following word.
            is_hyphen = raw.FPDFText_IsHyphen(text, index) == 1
            hyphens.append(is_hyphen)
            if is_hyphen:
                char = "-"
        generated = raw.FPDFText_IsGenerated(text, index) == 1
        if char.isspace():
            units.append(char)
            continue
        obj = raw.FPDFText_GetTextObject(text, index)
        key = cast(obj, c_void_p).value if obj else None
        metadata = objects.text_objects.get(key)
        if metadata is not None and key not in modes:
            mode = raw.FPDFTextObj_GetTextRenderMode(obj)
            modes[key] = visible_paint(obj, fill=mode in (0, 2, 4, 6), stroke=mode in (1, 2, 5, 6))
        allowed = False
        if modes.get(key) and raw.FPDFText_GetCharBox(text, index, left, right, bottom, top):
            order, clip, rectangular = metadata
            box = (left.value, bottom.value, right.value, top.value)
            allowed = (rectangular and area(box) > 0
                       and (contains(clip, box) if clip != objects.crop else area(overlap(clip, box)) > 0))
            if allowed:
                for paint_order, bounds in reversed(objects.images):
                    if paint_order <= order:
                        break
                    checks += 1
                    if checks > MAX_VISIBILITY_CHECKS:
                        raise InspectionLimit("visibility_limit")
                    if contains(bounds, box, .5):
                        allowed = False
                        break
        if allowed:
            visible += 1
            units.append(char)
            verified = (not generated and char != "\ufffd"
                        and raw.FPDFText_HasUnicodeMapError(text, index) == 0)
            inspected.append((char, verified, interrupted))
            interrupted = False
        else:
            hidden += 1
            interrupted = True

    if not visible:
        return "", visible, hidden, ()
    if hidden:
        body = "".join(units).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace").strip()
    else:
        # Preserve PDFium's existing extraction, including its Unicode and spacing handling.
        body = text.get_text_bounded(errors="replace").strip()
        if any(hyphens) and len(_HYPHEN_MARKER.findall(body)) == len(hyphens):
            flags = iter(hyphens)
            body = _HYPHEN_MARKER.sub(lambda match: "-" if next(flags) else match[0], body)
    return body, visible, hidden, native_fragments(body, inspected)


def _inspect(page, text, count: int, *, legacy_hyphens: bool) -> PageLayer:
    try:
        objects = page_objects(page)
        body, visible, hidden, fragments = _visible_text(text, count, objects, legacy_hyphens=legacy_hyphens)
    except InspectionLimit as error:
        return PageLayer("", "unread", 0, 0, 0, 0, 0, 0, error.args[0])
    denominator = area(objects.crop)
    raster_share = union_area(objects.rasters) / denominator
    vector_share = union_area(objects.vectors) / denominator
    visual = max(raster_share, vector_share) >= .01
    reason = "none"
    if body:
        route = "mixed" if visual else "text"
    elif visual or objects.sparse_visual:
        route = "scan"
    elif hidden or objects.evidence:
        route, reason = "unread", "no_visible_content"
    else:
        route = "blank"
    return PageLayer(body, route, hidden, visible, len(objects.rasters), len(objects.vectors),
                     round(raster_share * 1_000_000), round(vector_share * 1_000_000), reason, fragments)


def _png(page, number: int) -> tuple[bytes, int, int]:
    width, height = page.get_size()
    if not (isfinite(width) and isfinite(height) and min(width, height) > 0):
        raise PdfReadError("render_bounds", number)
    # Round up in PDFium, so reserve one row and one column before allocating its bitmap.
    scale = min(150 / 72, (MAX_IMAGE_EDGE - 1) / max(width, height),
                sqrt(MAX_PIXELS) / sqrt(width) / sqrt(height))
    while ceil(width * scale) * ceil(height * scale) > MAX_PIXELS:
        scale *= .999
    bitmap = page.render(scale=scale, grayscale=True, limit_image_cache=True)
    try:
        if (max(bitmap.width, bitmap.height) > MAX_IMAGE_EDGE
                or bitmap.width * bitmap.height > MAX_PIXELS or bitmap.n_channels != 1):
            raise PdfReadError("render_bounds", number)

        def chunk(tag: bytes, data: bytes) -> bytes:
            return (struct.pack(">I", len(data)) + tag + data
                    + struct.pack(">I", zlib.crc32(tag + data)))

        columns, lines = bitmap.width, bitmap.height
        pixels = memoryview(bitmap.buffer).cast("B")
        rows = b"".join(b"\x00" + pixels[start:start + bitmap.width].tobytes()
                        for start in range(0, bitmap.stride * bitmap.height, bitmap.stride))
        png = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", bitmap.width, bitmap.height, 8, 0, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(rows))
               + chunk(b"IEND", b""))
    finally:
        bitmap.close()
    if len(png) > MAX_PNG_BYTES:
        raise PdfReadError("png_limit", number)
    return png, columns, lines


def _normalize(text: str) -> str:
    return " ".join(text.casefold().split())


def _visual_answer(answer: str, body: str) -> str:
    if (not isinstance(answer, str) or len(answer) > MAX_PAGE_ANSWER
            or any(category(char) in {"Cc", "Cs"} and char not in "\n\r\t" for char in answer)):
        raise PdfReadError("invalid_page_answer")
    answer = answer.strip()
    if not answer:
        raise PdfReadError("model_abstained")
    if body:
        normalized = _normalize(answer)
        # Paragraphs can span single PDFium line wraps. Blank lines are paragraph breaks.
        paragraphs = re.split(r"\n[^\S\n]*\n", body.replace("\r\n", "\n").replace("\r", "\n"))
        for paragraph in paragraphs:
            native = _normalize(paragraph)
            if len(native) >= 40 and native in normalized:
                raise PdfReadError("native_text_repeated")
    return answer


def extract_text(source: bytes, event, *, page_reader: PageReader | None = None,
                 layer_only: bool = False, legacy_hyphens: bool = False) -> Extracted:
    """Collect bounded page outcomes in order, releasing the PDFium lock before dispatch."""
    # Import here so the direct reader has no provider dependency for the disabled route.
    if page_reader is not None:
        from .. import vision_trace
        from ..model_roles import ModelError

    number = None
    document = None
    try:
        with _pdfium_lock:
            document = pypdfium2.PdfDocument(source)
            page_count = len(document)
        event(9, "DOCUMENT_OPENED", function="extract_text", pages=page_count)
        if page_count > MAX_PAGES:
            raise PdfReadError("page_limit")

        summary = dict.fromkeys(("text", "mixed", "scan", "blank", "unread", "model_read", "visual_unread"), 0)
        native_pages = []
        visual_answers = {}
        visual_evidence = {}
        unread = {}      # page -> why the page model did not read it
        eligible = ""
        characters = native_size = additions = calls = 0
        for index in range(page_count):
            number = index + 1
            png = None
            visual_reason = "model_not_configured"
            with _pdfium_lock:
                page = document[index]
                try:
                    text = page.get_textpage()
                    count = text.count_chars()
                    characters += count
                    if characters > MAX_CHARACTERS:
                        raise PdfReadError("character_limit", number)
                    layer = _inspect(page, text, count, legacy_hyphens=legacy_hyphens)
                    native_size += len(layer.body)
                    if native_size > MAX_CHARACTERS:
                        raise PdfReadError("character_limit", number)
                    if layer.route in {"mixed", "scan"} and page_reader is not None:
                        if calls >= MAX_PAGE_CALLS:
                            visual_reason = "page_call_limit"
                        elif additions >= MAX_ADDITIONS:
                            visual_reason = "model_output_limit"
                        else:
                            try:
                                png, width, height = _png(page, number)
                            except (PdfReadError, pypdfium2.PdfiumError) as error:
                                visual_reason = error.args[0] if isinstance(error, PdfReadError) else "render_failed"
                                event(8, "PAGE_RENDER_FAILED", function="extract_text", page=number,
                                      reason=visual_reason, error_class=type(error).__name__)
                finally:
                    page.close()

            summary[layer.route] += 1
            native = layer.body
            native_pages.append(NativePage(layer.route, layer.fragments))
            if len(eligible) < MAX_ELIGIBLE_CHARACTERS and native:
                eligible = (eligible + ("\n\n" if eligible else "") + native)[:MAX_ELIGIBLE_CHARACTERS]
            event(8, "PAGE_READ", function="extract_text",
                  page=number, layer_characters=count, extracted_characters=len(native),
                  visible_characters=layer.visible, hidden_characters=layer.hidden,
                  raster_count=layer.rasters, vector_count=layer.vectors,
                  raster_ppm=layer.raster_ppm, vector_ppm=layer.vector_ppm,
                  route=layer.route, reason=layer.reason)
            if layer.route in {"mixed", "scan"} and not layer_only:
                started = monotonic()
                if png is not None:
                    event(8, "PAGE_RENDERED", function="extract_text", page=number,
                          bytes_count=len(png), width=width, height=height)
                    # The hint comes from the eligible native text read so far, this page included; the instance's
                    # default applies when the text gives none. No hint: the call and its log line stay as they were.
                    language = language_hint(eligible) or getattr(page_reader, "default_language", None)
                    event(8, "PAGE_MODEL_STARTED", function="extract_text", page=number,
                          **({"language": language} if language else {}))
                    calls += 1
                    try:
                        with vision_trace.reading("page", number, layer.route, False):
                            reply = (page_reader(number, png, layer.route, language=language) if language
                                     else page_reader(number, png, layer.route))
                            evidence = None
                            recovered = cut = 0
                            if isinstance(reply, dict):
                                try:
                                    validate_visual_shape(reply)
                                    # SPEC-108, R2: the lines its own quotes show are kept in the page's reading; a page lists
                                    # no lines (R1), and any it lists are ignored.
                                    reply = {key: value for key, value in reply.items() if key != "lines"}
                                    reply, recovered, cut = complete_text(
                                        reply, native, min(MAX_PAGE_ANSWER, max(0, MAX_ADDITIONS - additions)))
                                    evidence = validate_visual_answer(reply, mixed=layer.route == "mixed",
                                                                      allow_ungrounded=True)
                                except ValueError:
                                    raise PdfReadError("invalid_page_answer") from None
                                dropped_claims = len(reply["claims"]) - len(evidence["claims"])
                                dropped_credits = len(reply["credits"]) - len(evidence["credits"])
                                reply = evidence.pop("text")
                            answer = _visual_answer(reply, native)
                            if len(answer) + additions > MAX_ADDITIONS:
                                raise PdfReadError("model_output_limit")
                            # SPEC-108: said only for a page reading that was accepted.
                            if recovered:
                                event(9, "PAGE_TEXT_RECOVERED", function="extract_text", page=number,
                                      mode=layer.route, lines=recovered)
                            if cut:
                                event(9, "PAGE_TEXT_INCOMPLETE", function="extract_text", page=number,
                                      mode=layer.route, lines=cut)
                                note_not_run("text_incomplete")
                    except (ModelError, PdfReadError) as error:
                        visual_reason = error.args[0] if error.args else "model_error"
                        if not isinstance(visual_reason, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", visual_reason):
                            visual_reason = "model_error"
                        # How the transport child ended, when the refusal came from a dispatch: codes only.
                        ended = {key: getattr(error, key) for key in ("child_end", "transport_error")
                                 if isinstance(getattr(error, key, None), str)}
                        event(8, "PAGE_MODEL_REFUSED", function="extract_text", page=number,
                              reason=visual_reason, error_class=type(error).__name__, **ended)
                    else:
                        summary["model_read"] += 1
                        additions += len(answer)
                        visual_answers[number] = answer.replace("\r\n", "\n").replace("\r", "\n")
                        if evidence is not None:
                            visual_evidence[number] = evidence
                            event(9, "PAGE_EVIDENCE_VALIDATED", function="extract_text", page=number,
                                  claims=len(evidence["claims"]), credits=len(evidence["credits"]),
                                  dropped_claims=dropped_claims, dropped_credits=dropped_credits)
                        visual_reason = "none"
                    finally:
                        del png
                if visual_reason != "none":
                    summary["visual_unread"] += 1
                    note_not_run(visual_reason)
                    unread[number] = visual_reason
                event(8, "PAGE_FINISHED", function="extract_text", page=number, route=layer.route,
                      outcome=("read" if visual_reason == "none" else "partial" if native else "unread"),
                      reason=visual_reason, duration_ms=int((monotonic() - started) * 1000))
        pages = tuple(native_pages)
        body, spans = ("", []) if layer_only else assemble_body(pages, visual_answers)
        if not body and not OUTAGE.isdisjoint(unread.values()):
            # No text at all, and an outage or the limit left a page that can be read later: the note says of each that it was not read.
            for number, reason in unread.items():
                start, body = len(body.encode("utf-8")), f"{body}**Page {number} \u00b7 not read: the page could not be read ({reason}).**\n\n"
                spans.append({"start_byte": start, "end_byte": len(body.encode("utf-8")), "page": number, "eligible": False})
        if not body and not layer_only:
            raise PdfReadError("no_text" if summary["blank"] == page_count else "visual_unread", pages=summary)
        return Extracted(body, eligible, page_count, summary, pages, visual_answers, spans, visual_evidence)
    except pypdfium2.PdfiumError as error:
        reason = "encrypted_pdf" if error.err_code == raw.FPDF_ERR_PASSWORD else "malformed_pdf"
        raise PdfReadError(reason, number) from error
    except PdfReadError:
        raise
    except Exception as error:
        raise PdfReadError("unexpected_error", number) from error
    finally:
        if document is not None:
            with _pdfium_lock:
                document.close()
