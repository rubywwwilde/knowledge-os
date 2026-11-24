"""Fictional PDFs for T-022: one wordless drawing, drawn by code from shapes only, on pages with native text.

The drawing is boxes, a circle, a diamond and arrows rasterized from geometry; it holds no text object
and no glyph. Native text is set in a TrueType font passed by the caller, embedded whole, so the page
the model sees shows real letters in the text's own script.
"""

import struct
import zlib

RU = ("Станция наблюдений на побережье озера работает с начала весны. Каждое утро сотрудники записывают "
      "температуру воды, высоту волны и скорость ветра, а вечером переносят результаты в общий журнал. "
      "Журнал хранится в шкафу рядом с окном, и ключ от него есть только у дежурного. Если прибор "
      "показывает странные цифры, дежурный проверяет кабель, меняет батарейки и звонит начальнику смены. "
      "На схеме ниже показано, как данные от датчиков попадают в архив и какие проверки они проходят по "
      "дороге. Эту схему нарисовали для новых сотрудников, чтобы им было проще понять порядок работы станции.")
EN = ("The observation station on the lake shore has been running since early spring. Every morning the "
      "staff record the water temperature, the height of the waves and the speed of the wind, and in the "
      "evening they copy the results into the shared logbook. The logbook is kept in a cabinet by the "
      "window, and only the person on duty has the key. If an instrument shows strange numbers, the "
      "person on duty checks the cable, changes the batteries and calls the shift manager. The diagram "
      "below shows how the readings from the sensors reach the archive and which checks they pass on "
      "the way. It was drawn for new staff so that the order of work is easier to follow.")
UK = ("Станція спостережень на березі озера працює з початку весни. Щоранку працівники записують "
      "температуру води, висоту хвилі та швидкість вітру, а ввечері переносять результати до спільного "
      "журналу. Журнал зберігається в шафі біля вікна, і ключ від нього є лише в чергового. Якщо прилад "
      "показує дивні цифри, черговий перевіряє кабель, змінює батарейки й телефонує начальникові зміни. "
      "На схемі нижче видно, як дані від датчиків потрапляють до архіву і які перевірки вони проходять "
      "дорогою. Цю схему намалювали для нових співробітників, щоб їм було легше зрозуміти порядок "
      "роботи станції.")
MIXED = (RU.split(". ")[0] + ". " + RU.split(". ")[1] + ". " + RU.split(". ")[2] + ". ",
         ". ".join(EN.split(". ")[:3]) + ".")

PAGE_W, PAGE_H = 420, 594
DRAW_W, DRAW_H = 340, 200
DRAW_X, DRAW_Y = 40, 50


# --- the drawing: shapes only -------------------------------------------------------------------

def drawing():
    """Grayscale pixels, row by row, top row first."""
    w, h = DRAW_W, DRAW_H
    px = bytearray(b"\xff" * (w * h))

    def put(x, y, v):
        if 0 <= x < w and 0 <= y < h:
            px[y * w + x] = v

    def fill_rect(x0, y0, x1, y1, v):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                put(x, y, v)

    def rect(x0, y0, x1, y1, t=3, fill=None):
        if fill is not None:
            fill_rect(x0, y0, x1, y1, fill)
        fill_rect(x0, y0, x1, y0 + t - 1, 0)
        fill_rect(x0, y1 - t + 1, x1, y1, 0)
        fill_rect(x0, y0, x0 + t - 1, y1, 0)
        fill_rect(x1 - t + 1, y0, x1, y1, 0)

    def line(x0, y0, x1, y1, t=3):
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for i in range(steps + 1):
            x = round(x0 + (x1 - x0) * i / steps)
            y = round(y0 + (y1 - y0) * i / steps)
            fill_rect(x - t // 2, y - t // 2, x + t // 2, y + t // 2, 0)

    def circle(cx, cy, r, fill=None, t=3):
        for y in range(cy - r, cy + r + 1):
            for x in range(cx - r, cx + r + 1):
                d = (x - cx) ** 2 + (y - cy) ** 2
                if d <= r * r and fill is not None:
                    put(x, y, fill)
                if (r - t) ** 2 <= d <= r * r:
                    put(x, y, 0)

    def arrow(x0, y0, x1, y1):
        line(x0, y0, x1, y1)
        dx, dy = x1 - x0, y1 - y0
        n = max((dx * dx + dy * dy) ** 0.5, 1)
        ux, uy = dx / n, dy / n
        for s in range(0, 14):  # a filled head, wider toward its base
            cx, cy = x1 - ux * s, y1 - uy * s
            half = s * 0.55
            for k in range(-int(half), int(half) + 1):
                put(round(cx - uy * k), round(cy + ux * k), 0)

    rect(10, 20, 80, 70)
    rect(135, 20, 205, 70, fill=200)
    rect(260, 20, 330, 70)
    arrow(82, 45, 133, 45)
    arrow(207, 45, 258, 45)
    circle(170, 150, 32, fill=120)
    arrow(170, 72, 170, 115)
    # a diamond under the first box, reached from the circle
    cx, cy, r = 45, 150, 30
    for a, b, c, d in ((cx - r, cy, cx, cy - r), (cx, cy - r, cx + r, cy), (cx + r, cy, cx, cy + r),
                       (cx, cy + r, cx - r, cy)):
        line(a, b, c, d)
    arrow(136, 150, 78, 150)
    arrow(45, 118, 45, 72)
    rect(285, 125, 330, 175, fill=60)
    arrow(204, 150, 283, 150)
    return bytes(px)


# --- a TrueType font embedded whole ------------------------------------------------------------

class Font:
    def __init__(self, path):
        self.data = open(path, "rb").read()
        count = struct.unpack(">H", self.data[4:6])[0]
        self.tables = {}
        for i in range(count):
            tag, _, off, length = struct.unpack(">4sIII", self.data[12 + 16 * i:28 + 16 * i])
            self.tables[tag.decode()] = (off, length)
        self.units = struct.unpack(">H", self.data[self.tables["head"][0] + 18:self.tables["head"][0] + 20])[0]
        self.hmetrics = struct.unpack(">H", self.data[self.tables["hhea"][0] + 34:self.tables["hhea"][0] + 36])[0]
        self._cmap()

    def u16(self, at):
        return struct.unpack(">H", self.data[at:at + 2])[0]

    def _cmap(self):
        base = self.tables["cmap"][0]
        subtables = [struct.unpack(">HHI", self.data[base + 4 + 8 * i:base + 12 + 8 * i])
                     for i in range(self.u16(base + 2))]
        offset = next(o for p, e, o in subtables if (p, e) == (3, 1))
        at = base + offset
        assert self.u16(at) == 4, "expected a format 4 cmap"
        segs = self.u16(at + 6) // 2
        ends = at + 14
        starts = ends + 2 * segs + 2
        deltas = starts + 2 * segs
        ranges = deltas + 2 * segs
        self.segments = []
        for i in range(segs):
            self.segments.append((self.u16(ends + 2 * i), self.u16(starts + 2 * i),
                                  self.u16(deltas + 2 * i), self.u16(ranges + 2 * i), ranges + 2 * i))

    def glyph(self, char):
        code = ord(char)
        for end, start, delta, rng, where in self.segments:
            if code <= end:
                if code < start:
                    return 0
                if rng == 0:
                    return (code + delta) & 0xFFFF
                gid = self.u16(where + rng + 2 * (code - start))
                return (gid + delta) & 0xFFFF if gid else 0
        return 0

    def width(self, gid):
        hmtx = self.tables["hmtx"][0]
        index = min(gid, self.hmetrics - 1)
        return struct.unpack(">H", self.data[hmtx + 4 * index:hmtx + 4 * index + 2])[0] * 1000 // self.units


# --- the PDF ---------------------------------------------------------------------------------

def _stream(data, header=b""):
    return b"<< " + header + b" /Length %d >>\nstream\n" % len(data) + data + b"\nendstream"


def wrap(font, text, size, max_width):
    lines, line, used = [], "", 0.0
    for word in text.split():
        w = sum(font.width(font.glyph(c)) for c in word + " ") * size / 1000
        if line and used + w > max_width:
            lines.append(line.rstrip())
            line, used = "", 0.0
        line, used = line + word + " ", used + w
    if line:
        lines.append(line.rstrip())
    return lines


def build_pdf(font, paragraphs, *, with_drawing=True, white=False):
    """`paragraphs`: list of strings (may be empty for a scan-only page). Returns the PDF bytes."""
    size, leading, x, top = 11, 15, 36, PAGE_H - 50
    content = bytearray(b"1 g\n" if white else b"")  # white text: native and eligible, but not visible in the page picture
    used = {}
    y = top
    for paragraph in paragraphs:
        for line in wrap(font, paragraph, size, PAGE_W - 2 * x):
            gids = [font.glyph(c) for c in line]
            for c, g in zip(line, gids):
                used[g] = c
            hexed = "".join(f"{g:04X}" for g in gids)
            content += f"BT /F1 {size} Tf {x} {y} Td <{hexed}> Tj ET\n".encode()
            y -= leading
        y -= leading
    if with_drawing:
        content += f"q {DRAW_W} 0 0 {DRAW_H} {DRAW_X} {DRAW_Y} cm /Im Do Q\n".encode()
    cmap = ["/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /Adobe-Identity-UCS def",
            "/CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange"]
    items = sorted(used.items())
    for i in range(0, len(items), 100):
        chunk = items[i:i + 100]
        cmap.append(f"{len(chunk)} beginbfchar")
        cmap += [f"<{g:04X}> <{ord(c):04X}>" for g, c in chunk]
        cmap.append("endbfchar")
    cmap.append("endcmap CMapName currentdict /CMap defineresource pop end end")
    widths = " ".join(f"{g} [{font.width(g)}]" for g, _ in items)
    raw = font.data
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] /Contents 4 0 R "
         "/Resources << /Font << /F1 5 0 R >> /XObject << /Im 10 0 R >> >> >>").encode(),
        _stream(bytes(content)),
        b"<< /Type /Font /Subtype /Type0 /BaseFont /FictionFont /Encoding /Identity-H "
        b"/DescendantFonts [6 0 R] /ToUnicode 9 0 R >>",
        (b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /FictionFont /CIDSystemInfo << /Registry (Adobe) "
         b"/Ordering (Identity) /Supplement 0 >> /FontDescriptor 7 0 R /CIDToGIDMap /Identity /DW 600 /W ["
         + widths.encode() + b"] >>"),
        b"<< /Type /FontDescriptor /FontName /FictionFont /Flags 32 /FontBBox [-200 -250 1200 950] "
        b"/ItalicAngle 0 /Ascent 900 /Descent -200 /CapHeight 700 /StemV 80 /FontFile2 8 0 R >>",
        _stream(zlib.compress(raw), b"/Filter /FlateDecode /Length1 %d" % len(raw)),
        _stream("\n".join(cmap).encode()),
        _stream(zlib.compress(drawing()), b"/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace "
                b"/DeviceGray /BitsPerComponent 8 /Filter /FlateDecode" % (DRAW_W, DRAW_H)),
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        pdf += b"%010d 00000 n \n" % offset
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(pdf)


def cases(font):
    """The five fixtures of AC-8 by name, and `ru_white`, an extra whose Russian text is white on white."""
    return {
        "ru": build_pdf(font, [RU]),
        "en": build_pdf(font, [EN]),
        "uk": build_pdf(font, [UK]),
        "mixed": build_pdf(font, list(MIXED)),
        "scan": build_pdf(font, []),
        "ru_white": build_pdf(font, [RU], white=True),
    }
