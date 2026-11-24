"""Write invented pictures and an expectations file for SPEC-014. Every pixel and metadata value is made up.

Usage: image_fixtures.py NEW_DIRECTORY [--large]
"""

import argparse
import io
import json
import random
import struct
import zlib
from hashlib import sha256
from pathlib import Path

import numpy
import pillow_heif
from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

pillow_heif.register_heif_opener()

CAPTURED = "2026:05:14 10:22:31"
OFFSET = "+05:00"
PLANTED = {
    "make": "PlantedMake-Zebra", "model": "PlantedModel-Otter", "artist": "PlantedArtist-Heron",
    "serial": "PlantedSerial-0042", "comment": "PlantedComment-Lynx", "jpeg_comment": "PlantedJpegComment-Moth",
    "iptc": "PlantedByline-Vole", "xmp": "PlantedCreator-Newt", "png_text": "PlantedPngText-Fox",
    "png_itxt": "PlantedPngItxt-Wren", "tiff_description": "PlantedTiffDescription-Ibis",
    "tiff_host": "PlantedHost-Crane", "gif_comment": "PlantedGifComment-Seal",
}
# Tags planted in EXIF and how many of them the reader looks at (orientation, DateTimeOriginal, OffsetTimeOriginal).
EXIF_PLANTED = 4 + 4 + 4  # IFD0: orientation, make, model, artist; Exif IFD: two dates, serial, comment; GPS: four
EXIF_READ = 3


def font(size):
    return ImageFont.load_default(size=size)


def encode(image, fmt, **options):
    buffer = io.BytesIO()
    image.save(buffer, fmt, **options)
    return buffer.getvalue()


def gradient(width, height, seed=0):
    x = numpy.linspace(0, 255, width, dtype=numpy.uint8)[None, :].repeat(height, 0)
    y = numpy.linspace(255, 0, height, dtype=numpy.uint8)[:, None].repeat(width, 1)
    return Image.fromarray(numpy.dstack([x, y, ((x.astype(int) + y.astype(int) + seed * 40) // 2).astype(numpy.uint8)]))


def planted_exif(orientation=6):
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x010F], exif[0x0110], exif[0x013B] = PLANTED["make"], PLANTED["model"], PLANTED["artist"]
    sub = exif.get_ifd(0x8769)
    sub[0x9003], sub[0x9011] = CAPTURED, OFFSET
    sub[0xA431] = PLANTED["serial"]
    sub[0x9286] = b"ASCII\x00\x00\x00" + PLANTED["comment"].encode()
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2], gps[3], gps[4] = "N", (51.0, 30.0, 0.0), "E", (0.0, 7.0, 0.0)
    return exif


def xmp():
    return ('<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/">'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator><rdf:Seq><rdf:li>'
            f'{PLANTED["xmp"]}</rdf:li></rdf:Seq></dc:creator></rdf:Description></rdf:RDF></x:xmpmeta>'
            '<?xpacket end="w"?>').encode()


def add_iptc(jpeg):
    record = bytes([0x1C, 2, 80]) + struct.pack(">H", len(PLANTED["iptc"])) + PLANTED["iptc"].encode()
    if len(record) % 2:
        record += b"\0"
    resource = b"8BIM" + struct.pack(">H", 0x0404) + b"\0\0" + struct.pack(">I", len(record)) + record
    payload = b"Photoshop 3.0\0" + resource
    return jpeg[:2] + b"\xff\xed" + struct.pack(">H", len(payload) + 2) + payload + jpeg[2:]


def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


def raw_png(width, height, *, color_type=0, depth=8, extra=()):
    """A valid PNG of constant zero pixels, streamed so that huge dimensions stay cheap."""
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color_type]
    row = b"\0" + bytes((width * channels * depth + 7) // 8)
    compressor = zlib.compressobj(9)
    parts, batch = [], 64
    for start in range(0, height, batch):
        parts.append(compressor.compress(row * min(batch, height - start)))
    parts.append(compressor.flush())
    ihdr = struct.pack(">IIBBBBB", width, height, depth, color_type, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + b"".join(chunk(t, d) for t, d in extra)
            + chunk(b"IDAT", b"".join(parts)) + chunk(b"IEND", b""))


def g4_strip(page):
    """Compressed Group 4 bytes of one 1-bit page, with the photometric and fill order libtiff chose."""
    data = encode(page, "TIFF", compression="group4")
    with Image.open(io.BytesIO(data)) as probe:
        offset, count = probe.tag_v2[273][0], probe.tag_v2[279][0]
        return data[offset:offset + count], probe.tag_v2.get(262, 0), probe.tag_v2.get(266, 1)


def write_g4_tiff(pages):
    """pages: (declared_width, declared_height, strip, photometric, fill_order). Little endian, one strip each."""
    out = bytearray(b"II*\0\0\0\0\0")
    first = None
    previous_next = 4
    for width, height, strip, photometric, fill in pages:
        out += strip + (b"\0" if len(strip) % 2 else b"")
        strip_offset = len(out) - len(strip) - (len(strip) % 2)
        ifd = len(out)
        if first is None:
            first = ifd
        else:
            out[previous_next:previous_next + 4] = struct.pack("<I", ifd)
        entries = [(256, 4, width), (257, 4, height), (258, 3, 1), (259, 3, 4), (262, 3, photometric),
                   (266, 3, fill), (273, 4, strip_offset), (277, 3, 1), (278, 4, height), (279, 4, len(strip))]
        out += struct.pack("<H", len(entries))
        for tag, kind, value in entries:
            out += struct.pack("<HHII", tag, kind, 1, value)
        previous_next = len(out)
        out += struct.pack("<I", 0)
    out[4:8] = struct.pack("<I", first)
    return bytes(out)


def numbered_page(number, width=400, height=500):
    page = Image.new("1", (width, height), 1)
    draw = ImageDraw.Draw(page)
    draw.text((20, 20), f"PAGE {number}", font=font(90), fill=0)
    draw.rectangle((20 + number % 200, 200, 60 + number % 200, 240), fill=0)
    return page


def scan_pages():
    sentences = ["Delivery note for the Harbour Lantern Society.", "Twelve brass lamps were counted on arrival.",
                 "The crate was opened on Tuesday morning."]
    first = Image.new("L", (1200, 800), 255)
    draw = ImageDraw.Draw(first)
    for index, line in enumerate(sentences):
        draw.text((60, 80 + index * 120), line, font=font(48), fill=0)
    second = Image.new("L", (1200, 800), 255)
    ImageDraw.Draw(second).text((60, 300), "Reference code 7341-KESTREL", font=font(64), fill=0)
    return first, second


def scene():
    width, height = 900, 600
    sky = numpy.zeros((height, width, 3), dtype=numpy.uint8)
    sky[:, :, 0] = numpy.linspace(90, 200, height)[:, None]
    sky[:, :, 1] = numpy.linspace(150, 220, height)[:, None]
    sky[:, :, 2] = 255
    image = Image.fromarray(sky)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 450, width, height), fill=(70, 150, 60))
    draw.rectangle((300, 300, 560, 480), fill=(235, 220, 190))
    draw.polygon([(270, 300), (430, 190), (590, 300)], fill=(190, 30, 30))
    draw.rectangle((410, 390, 460, 480), fill=(110, 70, 40))
    draw.rectangle((700, 330, 730, 480), fill=(100, 65, 35))
    draw.ellipse((650, 220, 780, 350), fill=(30, 120, 40))
    draw.ellipse((90, 60, 190, 160), fill=(255, 220, 40))
    noise = numpy.random.RandomState(7).randint(-8, 9, (height, width, 3))
    return Image.fromarray(numpy.clip(numpy.asarray(image).astype(int) + noise, 0, 255).astype(numpy.uint8))


def graphic():
    image = Image.new("RGB", (800, 500), (250, 250, 250))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 330, 800, 430), fill=(20, 60, 200))
    for x in (200, 400, 600):
        draw.ellipse((x - 70, 40, x + 70, 180), fill=(220, 20, 20))
    return image


def diagram():
    image = Image.new("RGB", (900, 400), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((60, 140, 300, 260), outline=(0, 0, 0), width=5)
    draw.rectangle((600, 140, 840, 260), outline=(0, 0, 0), width=5)
    draw.text((110, 170), "Intake", font=font(52), fill=(0, 0, 0))
    draw.text((650, 170), "Archive", font=font(52), fill=(0, 0, 0))
    draw.line((310, 200, 580, 200), fill=(0, 0, 0), width=6)
    draw.polygon([(595, 200), (560, 178), (560, 222)], fill=(0, 0, 0))
    return image


RUSSIAN_LABELS = [
    "Приём", "Регистрация входящих писем в общем журнале", "Проверка комплектности документов поставщика",
    "Контроль", "Согласование графика поставок с заказчиком", "Сверка",
    "Подготовка сводного отчёта для архива Талвика", "Печать",
    "Передача подписанных актов в бухгалтерию склада", "Отправка",
    "Выдача разрешения на вывоз оборудования склада", "Архив"]
CYRILLIC_FONTS = ("/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf",
                  "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")


def russian_font(size):
    for candidate in CYRILLIC_FONTS:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    raise SystemExit("no Cyrillic font found; install DejaVu Sans or Liberation Sans")


def diagram_ru():
    """Twelve boxes in a snake of arrows, six labels of 40 or more characters."""
    assert sum(len(label) >= 40 for label in RUSSIAN_LABELS) >= 6
    font_ = russian_font(24)
    columns, box_w, box_h, gap = 4, 340, 150, 90
    width, height = columns * box_w + (columns + 1) * gap, 3 * box_h + 4 * gap
    image = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    centres = []
    for index, label in enumerate(RUSSIAN_LABELS):
        row, column = divmod(index, columns)
        column = column if row % 2 == 0 else columns - 1 - column
        x, y = gap + column * (box_w + gap), gap + row * (box_h + gap)
        draw.rectangle((x, y, x + box_w, y + box_h), outline=(0, 0, 0), width=4)
        words, lines, line = label.split(), [], ""
        for word in words:
            trial = (line + " " + word).strip()
            if draw.textlength(trial, font=font_) > box_w - 24 and line:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
        top = y + (box_h - 30 * len(lines)) // 2
        for number, text in enumerate(lines):
            draw.text((x + 12, top + number * 30), text, font=font_, fill=(0, 0, 0))
        centres.append((x, y))
    for (ax, ay), (bx, by) in zip(centres, centres[1:]):
        if ay == by:
            forward = bx > ax
            start, end = ((ax + box_w, ay + box_h // 2), (bx, by + box_h // 2)) if forward else (
                (ax, ay + box_h // 2), (bx + box_w, by + box_h // 2))
            draw.line((start, end), fill=(0, 0, 0), width=5)
            sign = 1 if forward else -1
            draw.polygon([end, (end[0] - sign * 18, end[1] - 11), (end[0] - sign * 18, end[1] + 11)], fill=(0, 0, 0))
        else:
            start, end = (ax + box_w // 2, ay + box_h), (bx + box_w // 2, by)
            draw.line((start, end), fill=(0, 0, 0), width=5)
            draw.polygon([end, (end[0] - 11, end[1] - 18), (end[0] + 11, end[1] - 18)], fill=(0, 0, 0))
    return image


def build(directory, *, large=False):
    """Write every fixture and return the expectations mapping."""
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    expect = {}

    def put(name, data, **facts):
        (root / name).write_bytes(data)
        expect[name] = {"sha256": sha256(data).hexdigest(), "size_bytes": len(data), **facts}

    exif = planted_exif().tobytes()
    base = gradient(4032, 3024)
    common = {"captured_at": "2026-05-14T10:22:31+05:00", "exif_tags_dropped": EXIF_PLANTED - EXIF_READ}
    jpeg = add_iptc(encode(base, "JPEG", quality=60, exif=exif, comment=PLANTED["jpeg_comment"].encode(), xmp=xmp()))
    put("rotated.jpg", jpeg, media_type="image/jpeg", picture_format="JPEG", units=[[3024, 4032]],
        frames_ignored=0, **common)
    second = gradient(400, 300, 2)
    put("pair.mpo", encode(gradient(400, 300, 1), "MPO", save_all=True, append_images=[second]),
        media_type="image/jpeg", picture_format="JPEG", units=[[400, 300]], frames_ignored=1)
    small = gradient(1008, 756)
    put("exif.heic", encode(small, "HEIF", exif=exif, xmp=xmp()), media_type="image/heic", picture_format="HEIF",
        units=[[756, 1008]], frames_ignored=0, **common)
    put("two.heic", encode(gradient(320, 240), "HEIF", save_all=True, append_images=[gradient(160, 120, 3)]),
        media_type="image/heic", picture_format="HEIF", units=[[320, 240], [160, 120]], frames_ignored=0)
    frames = [gradient(200, 150, index) for index in range(5)]
    still = frames[0]
    put("still.png", encode(still, "PNG"), media_type="image/png", picture_format="PNG", units=[[200, 150]], frames_ignored=0)
    put("anim.png", encode(still, "PNG", save_all=True, append_images=frames[1:]), media_type="image/png",
        picture_format="PNG", units=[[200, 150]], frames_ignored=4)
    put("still.webp", encode(still, "WEBP", xmp=xmp()), media_type="image/webp", picture_format="WEBP",
        units=[[200, 150]], frames_ignored=0)
    put("anim.webp", encode(still, "WEBP", save_all=True, append_images=frames[1:]), media_type="image/webp",
        picture_format="WEBP", units=[[200, 150]], frames_ignored=4)
    put("still.avif", encode(still, "AVIF"), media_type="image/avif", picture_format="AVIF", units=[[200, 150]], frames_ignored=0)
    put("anim.avif", encode(still, "AVIF", save_all=True, append_images=frames[1:]), media_type="image/avif",
        picture_format="AVIF", units=[[200, 150]], frames_ignored=4)
    pages = [numbered_page(number) for number in (1, 2, 3)]
    strips = [g4_strip(page) for page in pages]
    put("three.tif", write_g4_tiff([(400, 500, *entry) for entry in strips]), media_type="image/tiff",
        picture_format="TIFF", units=[[400, 500]] * 3, frames_ignored=0)
    put("lzw.tif", encode(gradient(300, 200).convert("L"), "TIFF", compression="tiff_lzw"),
        media_type="image/tiff", picture_format="TIFF", units=[[300, 200]], frames_ignored=0)
    put("anim.gif", encode(frames[0].convert("P"), "GIF", save_all=True,
                           append_images=[f.convert("P") for f in frames[1:]]),
        media_type="image/gif", picture_format="GIF", units=[[200, 150]], frames_ignored=4)
    put("still.bmp", encode(still, "BMP"), media_type="image/bmp", picture_format="BMP", units=[[200, 150]], frames_ignored=0)
    put("cmyk.jpg", encode(still.convert("CMYK"), "JPEG"), media_type="image/jpeg", picture_format="JPEG",
        units=[[200, 150]], frames_ignored=0)
    gray16 = Image.fromarray(numpy.array([[0, 32768, 65535]], dtype=numpy.uint16))
    put("gray16.png", encode(gray16, "PNG"), media_type="image/png", picture_format="PNG", units=[[3, 1]], frames_ignored=0)
    rgba = Image.new("RGBA", (120, 80), (0, 0, 0, 0))
    ImageDraw.Draw(rgba).ellipse((20, 10, 100, 70), fill=(200, 0, 0, 255))
    put("rgba.png", encode(rgba, "PNG"), media_type="image/png", picture_format="PNG", units=[[120, 80]], frames_ignored=0)

    # planted metadata beyond EXIF
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", PLANTED["png_text"])
    info.add_itxt("Author", PLANTED["png_itxt"])
    put("planted.png", encode(still, "PNG", pnginfo=info), media_type="image/png", picture_format="PNG",
        units=[[200, 150]], frames_ignored=0)
    tiff_info = {315: PLANTED["artist"], 270: PLANTED["tiff_description"], 316: PLANTED["tiff_host"]}
    from PIL import TiffImagePlugin
    directory_tags = TiffImagePlugin.ImageFileDirectory_v2()
    for tag, value in tiff_info.items():
        directory_tags[tag] = value
    put("planted.tif", encode(still.convert("L"), "TIFF", tiffinfo=directory_tags), media_type="image/tiff",
        picture_format="TIFF", units=[[200, 150]], frames_ignored=0)
    put("planted.gif", encode(still.convert("P"), "GIF", comment=PLANTED["gif_comment"].encode()),
        media_type="image/gif", picture_format="GIF", units=[[200, 150]], frames_ignored=0)

    # AC-4
    noise = Image.fromarray(numpy.random.RandomState(3).randint(0, 256, (3024, 4032, 3), dtype=numpy.uint8))
    put("noise.jpg", encode(noise, "JPEG", quality=92), media_type="image/jpeg", picture_format="JPEG", units=[[4032, 3024]], frames_ignored=0)
    put("wide.png", raw_png(29_999, 1), media_type="image/png", picture_format="PNG", units=[[29_999, 1]], frames_ignored=0)
    palette = Image.new("P", (40, 20), 0)
    palette.putpalette([255, 0, 0, 0, 0, 0] + [0, 0, 0] * 254)
    ImageDraw.Draw(palette).rectangle((10, 5, 30, 15), fill=1)
    put("transparent.gif", encode(palette, "GIF", transparency=0), media_type="image/gif", picture_format="GIF",
        units=[[40, 20]], frames_ignored=0)
    put("truncated.jpg", encode(gradient(800, 600), "JPEG")[:2500],
        media_type="image/jpeg", picture_format="JPEG", units=[[800, 600]], frames_ignored=0, reason="picture_malformed")
    lzw = bytearray(encode(noise.resize((600, 400)).convert("L"), "TIFF", compression="tiff_lzw"))
    middle = len(lzw) // 2
    lzw[middle:middle + 4000] = random.Random(5).randbytes(4000)
    put("corrupt_lzw.tif", bytes(lzw), media_type="image/tiff", picture_format="TIFF", units=[[600, 400]],
        frames_ignored=0, reason="picture_malformed")

    # AC-3
    put("bomb.png", raw_png(20_000, 20_000), reason="picture_limit", limit="pixels")
    put("band.png", raw_png(10_000, 10_000), reason="picture_limit", limit="pixels", decoder_warnings_min=1)
    put("edge.png", raw_png(30_001, 1), reason="picture_limit", limit="edge")
    tiny = g4_strip(Image.new("1", (8, 8), 1))
    put("pages_2001.tif", write_g4_tiff([(8, 8, *tiny)] * 2001), reason="picture_limit", limit="units")
    put("huge_second_page.tif", write_g4_tiff([(8, 8, *tiny), (60_000, 60_000, *tiny)]), reason="picture_limit", limit="edge")
    put("long_text.png", raw_png(4, 4, extra=[(b"zTXt", b"Comment\0\0" + zlib.compress(b"A" * (2 * 1024 * 1024)))]),
        reason="picture_malformed")
    put("random.bin", random.Random(11).randbytes(4096), reason="picture_unsupported")
    zipped = io.BytesIO()
    import zipfile
    with zipfile.ZipFile(zipped, "w") as archive:
        archive.writestr("note.txt", "invented")
    put("archive.zip", zipped.getvalue(), reason="picture_unsupported")
    put("movie.mp4", b"\0\0\0\x18ftypmp42\0\0\0\0mp42isom" + bytes(64), reason="picture_unsupported")
    put("drawing.eps", b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\n0 0 moveto 10 10 lineto stroke\n",
        reason="picture_unsupported")
    put("drawing.svg", b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>',
        reason="picture_unsupported")
    put("truncated.heic", (root / "exif.heic").read_bytes()[:60], reason="picture_unsupported")
    put("float.tif", encode(Image.new("F", (8, 8), 0.5), "TIFF"), reason="picture_unsupported")
    put("lab.tif", encode(Image.new("LAB", (8, 8), (50, 0, 0)), "TIFF"), reason="picture_unsupported")
    put("empty.bin", b"", reason="empty_source")
    put("oversized.bin", bytes(51 * 1024 * 1024), reason="source_limit")

    # AC-5 to AC-8
    first, second_page = scan_pages()
    put("scan.tif", encode(first, "TIFF", save_all=True, append_images=[second_page], compression="tiff_lzw"),
        units=[[1200, 800]] * 2, code="7341-KESTREL")
    put("scene.heic", encode(scene(), "HEIF", quality=70), units=[[900, 600]])
    put("graphic.png", encode(graphic(), "PNG"), units=[[800, 500]])
    put("diagram.png", encode(diagram(), "PNG"), units=[[900, 400]])
    put("diagram_ru.png", encode(diagram_ru(), "PNG"), units=[[4 * 340 + 5 * 90, 3 * 150 + 4 * 90]],
        labels=RUSSIAN_LABELS)
    strips17 = [g4_strip(numbered_page(number)) for number in range(1, 18)]
    put("pages_17.tif", write_g4_tiff([(400, 500, *entry) for entry in strips17]), units=[[400, 500]] * 17)
    if large:
        put("largest.png", encode(_largest(), "PNG", compress_level=3), units=[[10_000, 7_999]])
        distinct = [g4_strip(numbered_page(number, 1000, 1400)) for number in range(1, 2001)]
        put("pages_2000.tif", write_g4_tiff([(1000, 1400, *entry) for entry in distinct]), units=[[1000, 1400]] * 2000)
        same = g4_strip(numbered_page(7, 1000, 1400))
        put("pages_2000_same.tif", write_g4_tiff([(1000, 1400, *same)] * 2000), units=[[1000, 1400]] * 2000)
    (root / "expectations.json").write_text(json.dumps(expect, indent=1, sort_keys=True))
    return expect


def _largest():
    rng = numpy.random.RandomState(1)
    base = rng.randint(0, 256, (7999, 100, 4), dtype=numpy.uint8)
    array = numpy.tile(base, (1, 100, 1))
    array[:, :, 3] = 255
    array[:200, :, 3] = 0
    return Image.fromarray(array)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory")
    parser.add_argument("--large", action="store_true", help="also write the AC-12 inputs (about 1 GB of memory)")
    arguments = parser.parse_args()
    root = Path(arguments.directory)
    if root.exists() and any(root.iterdir()):
        raise SystemExit("directory must be new or empty")
    expect = build(root, large=arguments.large)
    print(json.dumps({"directory": str(root), "files": sorted(expect)}))


if __name__ == "__main__":
    main()
