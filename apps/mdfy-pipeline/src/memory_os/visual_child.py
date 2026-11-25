"""Decode one picture in an isolated child process.

Started by visual_input.py as `python -I visual_child.py inspect` or `... normalize UNIT`, with an
empty environment. The source bytes arrive on stdin. The answer on stdout is a four-byte big-endian
length, a JSON header and then, for a normalization, the PNG. Nothing else is ever printed: warnings
are counted by category, and whatever a C decoder writes to standard error is captured and discarded
by the parent. This file imports nothing from the package, because `-I` keeps its directory off the
module path.
"""

import io
import json
import math
import os
import re
import struct
import sys
import threading
import time
import warnings
from collections import Counter
from datetime import datetime

ALLOWED = ("JPEG", "BMP", "TIFF", "HEIF", "PNG", "GIF", "WEBP", "AVIF")
MULTI_UNIT = ("TIFF", "HEIF")
MAX_PIXELS = 80_000_000
MAX_DECODE_EDGE = 30_000
MAX_UNITS = 2_000
MAX_EDGE = 2_048
MAX_OUT_PIXELS = 4_000_000
MAX_PNG_BYTES = 4 * 1024 * 1024
MAX_STEPS = 8
SUPPORTED_MODES = frozenset({"1", "L", "I;16", "I;16L", "I;16B", "I;16N", "LA", "La", "P", "PA",
                             "RGB", "RGBX", "RGBA", "RGBa", "CMYK", "YCbCr"})
SIXTEEN_BIT = {"I;16": "<u2", "I;16L": "<u2", "I;16B": ">u2", "I;16N": "=u2"}
EXIF_POINTERS = {0x8769, 0x8825, 0xA005}
# Tags that describe how a TIFF page is stored. They are not metadata about the subject.
TIFF_STRUCTURE = {254, 255, 256, 257, 258, 259, 262, 263, 266, 273, 274, 277, 278, 279, 280, 281, 282, 283,
                  284, 286, 287, 296, 320, 322, 323, 324, 325, 338, 339, 340, 341, 530, 531, 532}
MEMORY_LIMIT_BYTES = 4 << 30       # what one decoder child may hold (SPEC-014, "The child's memory limit")
MEMORY_EXIT_STATUS = 77            # the status of a child the watchdog ended
WATCHDOG_SECONDS = 0.02
READ_IFD0 = {0x0112}
READ_EXIF = {0x9003, 0x9004, 0x9011, 0x9012}


class Refuse(Exception):
    def __init__(self, reason, error_class="", limit=None):
        super().__init__(reason)
        self.reason = reason
        self.error_class = error_class
        self.limit = limit


def _peak_bytes():
    import resource
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def guard_memory(limit):
    """Hold the child to `limit` bytes before anything heavy is imported. Returns `rlimit` or `watchdog`.

    Where the OS accepts RLIMIT_AS (Linux), a failed allocation raises MemoryError. Where it refuses it (macOS),
    a daemon thread reads the child's own peak resident size every 20 ms and ends the process above the limit.
    """
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        return "rlimit"
    except (ImportError, ValueError, OSError):
        pass

    def watch():
        while True:
            time.sleep(WATCHDOG_SECONDS)
            if _peak_bytes() > limit:
                os._exit(MEMORY_EXIT_STATUS)

    threading.Thread(target=watch, daemon=True).start()
    return "watchdog"


def _open(data):
    from PIL import Image, UnidentifiedImageError
    try:
        return Image.open(io.BytesIO(data), formats=list(ALLOWED))
    except UnidentifiedImageError as error:
        raise Refuse("picture_unsupported", type(error).__name__) from None
    except Image.DecompressionBombError as error:
        raise Refuse("picture_limit", type(error).__name__, "pixels") from None
    except MemoryError as error:
        raise Refuse("picture_limit", type(error).__name__, "memory") from None
    except Exception as error:
        raise Refuse("picture_malformed", type(error).__name__) from None


def _seek(image, index):
    from PIL import Image
    try:
        if index:
            image.seek(index)
    except Image.DecompressionBombError as error:
        raise Refuse("picture_limit", type(error).__name__, "pixels") from None
    except MemoryError as error:
        raise Refuse("picture_limit", type(error).__name__, "memory") from None
    except Exception as error:
        raise Refuse("picture_malformed", type(error).__name__) from None


def _check_unit(image):
    """Mode first, then size, as the specification orders the refusals."""
    if image.mode not in SUPPORTED_MODES:
        raise Refuse("picture_unsupported", "UnsupportedMode")
    width, height = image.size
    if max(width, height) > MAX_DECODE_EDGE:
        raise Refuse("picture_limit", "PictureLimit", "edge")
    if width * height > MAX_PIXELS:
        raise Refuse("picture_limit", "PictureLimit", "pixels")


def _unit_count(image):
    try:
        declared = int(getattr(image, "n_frames", 1))
    except MemoryError as error:
        raise Refuse("picture_limit", type(error).__name__, "memory") from None
    except Exception as error:
        raise Refuse("picture_malformed", type(error).__name__) from None
    if image.format in MULTI_UNIT:
        if declared > MAX_UNITS:
            raise Refuse("picture_limit", "PictureLimit", "units")
        return declared, 0
    return 1, max(0, declared - 1)


def _text(value):
    if isinstance(value, bytes):
        value = value.decode("ascii", "replace")
    return value.strip("\x00 ") if isinstance(value, str) else None


def _exif(image):
    """Return orientation, capture date, invalid flag and the number of tags left unread."""
    try:
        exif = image.getexif()
        ifd0 = {tag: value for tag, value in exif.items() if tag not in EXIF_POINTERS}
        if image.format == "TIFF":
            ifd0 = {tag: value for tag, value in ifd0.items() if tag not in TIFF_STRUCTURE or tag == 0x0112}
        sub = {}
        for name, pointer in (("exif", 0x8769), ("gps", 0x8825), ("interop", 0xA005)):
            try:
                sub[name] = {tag: value for tag, value in exif.get_ifd(pointer).items()
                             if tag not in EXIF_POINTERS}
            except Exception:
                sub[name] = {}
        read = len(READ_IFD0 & ifd0.keys()) + len(READ_EXIF & sub["exif"].keys())
        dropped = len(ifd0) + sum(len(part) for part in sub.values()) - read
        orientation = ifd0.get(0x0112, 1)
        if image.format == "TIFF":
            orientation = image.tag_v2.get(0x0112, 1)
        captured, invalid = _capture(sub["exif"])
        return orientation, captured, invalid, dropped
    except MemoryError:
        raise
    except Exception:
        return 1, None, 1, 0


def _capture(exif_ifd):
    for date_tag, offset_tag in ((0x9003, 0x9011), (0x9004, 0x9012)):
        if date_tag not in exif_ifd:
            continue
        date = _text(exif_ifd[date_tag])
        try:
            if not date or not re.fullmatch(r"\d{4}:\d{2}:\d{2} \d{2}:\d{2}:\d{2}", date):
                raise ValueError()
            datetime.strptime(date, "%Y:%m:%d %H:%M:%S")
        except ValueError:
            return None, 1
        text = date[:10].replace(":", "-") + "T" + date[11:]
        invalid = 0
        offset = _text(exif_ifd.get(offset_tag)) if offset_tag in exif_ifd else None
        if offset_tag in exif_ifd:
            if offset and re.fullmatch(r"[+-]\d{2}:\d{2}", offset) and int(offset[1:3]) <= 23 and int(offset[4:]) <= 59:
                text += offset
            else:
                invalid = 1
        return text, invalid
    return None, 0


def _orientation(value):
    return value if isinstance(value, int) and 1 <= value <= 8 else 1


def _unit_orientation(image, index, first):
    if image.format == "TIFF":
        return _orientation(image.tag_v2.get(0x0112, 1))
    if index == 0:
        return _orientation(first)
    if image.format == "HEIF":
        try:
            from PIL import Image
            blob = image.info.get("exif")
            if blob:
                exif = Image.Exif()
                exif.load(blob)
                return _orientation(exif.get(0x0112, 1))
        except Exception:
            pass
    return 1


def _media_type(image, data):
    name = image.format
    if name in ("JPEG", "MPO"):
        return "image/jpeg", "JPEG"
    if name == "HEIF":
        brand = bytes(data[8:12])
        return ("image/heic" if brand in (b"heic", b"heix") else "image/heif"), "HEIF"
    return "image/" + name.lower(), name


def inspect(data):
    image = _open(data)
    media_type, picture_format = _media_type(image, data)
    count, ignored = _unit_count(image)
    first = captured = None
    invalid = dropped = 0
    units = []
    for index in range(count):
        _seek(image, index)
        _check_unit(image)
        if index == 0:
            first, captured, invalid, dropped = _exif(image)
        orientation = _unit_orientation(image, index, first)
        width, height = image.size
        if orientation >= 5:
            width, height = height, width
        units.append([width, height])
    return {"ok": True, "decoder_format": image.format, "media_type": media_type,
            "picture_format": picture_format, "units": units, "frames_ignored": ignored,
            "captured_at": captured, "capture_invalid": invalid, "exif_tags_dropped": dropped}, b""


def _sixteen(image):
    import numpy
    from PIL import Image
    raw = numpy.frombuffer(image.tobytes(), dtype=SIXTEEN_BIT[image.mode]).reshape(image.height, image.width)
    return Image.fromarray(((raw.astype(numpy.uint32) * 255 + 32767) // 65535).astype(numpy.uint8))


def _eight_bit(image):
    from PIL import Image
    mode = image.mode
    if mode == "L" or mode == "RGB":
        return image
    if mode == "1":
        return image.convert("L")
    if mode in SIXTEEN_BIT:
        return _sixteen(image)
    if mode in ("LA", "La"):
        if mode == "La":
            image = image.convert("LA")
        background = Image.new("L", image.size, 255)
        background.paste(image.convert("L"), mask=image.getchannel("A"))
        return background
    if mode in ("RGBA", "RGBa", "PA") or (mode == "P" and "transparency" in image.info):
        if mode != "RGBA":
            image = image.convert("RGBA")
        background = Image.new("RGB", image.size, (255, 255, 255))
        background.paste(image, mask=image.getchannel("A"))
        return background
    return image.convert("RGB")


def _orient(image, orientation):
    from PIL import Image
    method = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
              4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
              6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
              8: Image.Transpose.ROTATE_90}.get(orientation)
    return image if method is None else image.transpose(method)


def _png(image):
    image.info = {}
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def normalize(data, unit):
    from PIL import Image
    image = _open(data)
    count, _ = _unit_count(image)
    if not 1 <= unit <= count:
        raise Refuse("picture_malformed", "UnitOutOfRange")
    first = _exif(image)[0] if image.format != "TIFF" else 1
    _seek(image, unit - 1)
    _check_unit(image)
    source_mode = image.mode
    source_format = image.format
    orientation = _unit_orientation(image, unit - 1, first)
    width, height = image.size
    shown_w, shown_h = (height, width) if orientation >= 5 else (width, height)
    factor = min(1.0, MAX_EDGE / max(shown_w, shown_h), math.sqrt(MAX_OUT_PIXELS / (shown_w * shown_h)))
    try:
        if image.format in ("JPEG", "MPO") and factor < 1:
            want = (max(1, int(shown_w * factor)), max(1, int(shown_h * factor)))
            image.draft(None, want[::-1] if orientation >= 5 else want)
        image.load()
        oriented = _orient(_eight_bit(image), orientation)
    except MemoryError as error:
        raise Refuse("picture_limit", type(error).__name__, "memory") from None
    except Exception as error:
        raise Refuse("picture_malformed", type(error).__name__) from None
    image = None
    steps = 0
    while True:
        try:
            if factor < 1:
                size = (max(1, int(shown_w * factor)), max(1, int(shown_h * factor)))
                scaled = oriented if oriented.size == size else oriented.resize(size, Image.Resampling.LANCZOS)
            else:
                scaled = oriented
            png = _png(scaled.copy() if scaled is oriented else scaled)
        except MemoryError as error:
            raise Refuse("picture_limit", type(error).__name__, "memory") from None
        except Exception as error:
            raise Refuse("picture_malformed", type(error).__name__) from None
        if len(png) <= MAX_PNG_BYTES:
            break
        if steps == MAX_STEPS:
            raise Refuse("visual_image_limit", "PictureLimit")
        steps += 1
        factor *= 0.85
    header = {"ok": True, "width": scaled.width, "height": scaled.height, "steps": steps,
              "mode": source_mode, "source_format": source_format}
    return header, png


def _option(argv, name):
    for item in argv:
        if item.startswith(name + "="):
            return int(item.split("=", 1)[1])
    return None


def main(argv, guard="rlimit"):
    command = argv[1]
    unit = int(argv[2]) if command == "normalize" else 0
    report = "--rss" in argv
    allocate = _option(argv, "--allocate-mb")    # test-only: hold this many MB, touched, before decoding
    data = sys.stdin.buffer.read()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            held = []
            for _ in range(0, allocate or 0, 64):
                held.append(bytearray(b"\x01") * (min(64, allocate - 64 * len(held)) << 20))
            header, payload = inspect(data) if command == "inspect" else normalize(data, unit)
        except Refuse as refusal:
            header, payload = {"ok": False, "reason": refusal.reason,
                               "error_class": refusal.error_class, "limit": refusal.limit}, b""
        except MemoryError:
            header, payload = {"ok": False, "reason": "picture_limit", "error_class": "MemoryError",
                               "limit": "memory"}, b""
        except Exception as error:
            header, payload = {"ok": False, "reason": "picture_malformed",
                               "error_class": type(error).__name__, "limit": None}, b""
    header["warnings"] = dict(Counter(item.category.__name__ for item in caught))
    header["memory_guard"] = guard
    if report:
        header["max_rss_bytes"] = _peak_bytes()
    encoded = json.dumps(header).encode()
    sys.stdout.buffer.write(struct.pack(">I", len(encoded)) + encoded + payload)
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    limit = _option(sys.argv, "--memory-limit-mb")
    # The limit is set before Pillow is imported; HEIC decoding is registered here, and the service process
    # never imports Pillow.
    guard = guard_memory(MEMORY_LIMIT_BYTES if limit is None else limit << 20)
    import pillow_heif
    pillow_heif.register_heif_opener()
    raise SystemExit(main(sys.argv, guard))
