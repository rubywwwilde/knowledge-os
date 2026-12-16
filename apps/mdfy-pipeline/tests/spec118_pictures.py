"""SPEC-118: invented pictures the tests draw at run time (Dauren Alzhanov's bakery in Almaty), and their truth lines.

Nothing is read from disk but the system fonts of the pictures; each picture is built from a fixed seed. Without the
fonts a test that needs them skips."""

import io
import random
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = Path("/System/Library/Fonts/Supplemental")
TIMES, TIMES_BOLD, ARIAL, ARIAL_BOLD = (FONTS / name for name in (
    "Times New Roman.ttf", "Times New Roman Bold.ttf", "Arial.ttf", "Arial Bold.ttf"))
needs_fonts = pytest.mark.skipif(not all(f.is_file() for f in (TIMES, TIMES_BOLD, ARIAL, ARIAL_BOLD)),
                                 reason="the fonts of the invented pictures are not on this Mac")

VOCAB = ("flour sugar yeast butter milk eggs salt raisins walnuts sesame poppy honey cream cheese apricots dates "
         "sourdough baguette loaf rolls buns croissant samsa baursak lepeshka tandyr rye wheat oven tray crate "
         "delivery invoice supplier warehouse driver morning evening shift baker cashier counter shelf receipt "
         "Monday Tuesday Wednesday Thursday Friday Saturday Almaty Medeu Bostandyk Auezov Abay Dostyk Satpayev "
         "order total balance paid due price weight portion dozen boxes bags litres kilograms packed checked "
         "fresh frozen sliced whole glazed salted sweet spiced dark light fine coarse premium standard").split()


def sentence(rng, font, width, draw):
    words = []
    while True:
        w = rng.choice(VOCAB) if rng.random() > 0.22 else rng.choice(
            [str(rng.randint(2, 980)), f"{rng.randint(1, 99)},{rng.randint(100, 999)}", f"No.{rng.randint(1000, 9999)}"])
        if draw.textlength(" ".join(words + [w]), font=font) > width:
            return " ".join(words)
        words.append(w)


def encode(image, fmt, **options):
    out = io.BytesIO()
    image.save(out, fmt, **options)
    return out.getvalue()


def px(pt, dpi):
    return round(pt * dpi / 72)


def noisy(image, sigma, seed, blur=0.5):
    arr = np.asarray(image).astype(np.float32) + np.random.default_rng(seed).normal(0, sigma, (image.height, image.width))
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(blur))


def scan(*, seed=1, size=(1224, 1584), dpi=144, points=(11, 10), per_group=16):
    """A scanned page saved as a picture: lines of 11 and 10 pt, a slight tilt and noise. Returns (PNG bytes, lines)."""
    rng = random.Random(seed)
    width, height = size
    page = Image.new("L", size, 255)
    draw = ImageDraw.Draw(page)
    lines, y = [], 120
    for pt in points:
        font = ImageFont.truetype(str(TIMES), px(pt, dpi))
        for _ in range(per_group):
            text = sentence(rng, font, width - 240, draw)
            draw.text((120, y), text, font=font, fill=20)
            y += round(px(pt, dpi) * 1.3)
            lines.append(text)
        y += px(pt, dpi)
    assert y < height - 60
    page = page.rotate(0.6, resample=Image.BICUBIC, fillcolor=255)
    return encode(noisy(page, 10, seed), "PNG"), lines


def screenshot(*, seed=2, size=(1179, 2556)):
    """A phone screenshot: rows of a 16-17 px bold title, a 15-16 px grey line and a time. Returns (PNG, lines)."""
    rng = random.Random(seed)
    width, height = size
    shot = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(shot)
    draw.rectangle((0, 0, width, 60), fill=(247, 247, 247))
    names = ["Dauren Alzhanov", "Aigerim Bekova", "Medeu branch", "Night shift", "Supplier Kazmuka", "Driver Nurlan"]
    lines, y = [], 75
    while y < height - 70:
        big, small = rng.choice([16, 17]), rng.choice([15, 16])
        bold, light = ImageFont.truetype(str(ARIAL_BOLD), big), ImageFont.truetype(str(ARIAL), small)
        title = f"{rng.choice(names)} {rng.choice(['order', 'note', 'invoice', 'reminder', 'tray'])} {rng.randint(100, 999)}"
        sub = sentence(rng, light, width - 48 - 160, draw)
        draw.text((48, y), title, font=bold, fill=(17, 17, 17))
        draw.text((48, y + big + 6), sub, font=light, fill=(100, 100, 100))
        lines += [title, sub]
        y += big + small + 22
    return encode(shot, "PNG"), lines


def photo(*, seed=3, size=(4032, 3024)):
    """A phone photo of a printed A4 page (a 14 pt title, then 10, 9 and 8 pt lines), with perspective, uneven
    light, blur and noise, as a JPEG. Returns (JPEG, lines)."""
    rng = random.Random(seed)
    dpi = 300
    page = Image.new("L", (2480, 3508), 255)
    draw = ImageDraw.Draw(page)
    left, y, width = 295, 300, 2480 - 2 * 295
    title = "Alzhanov Bakery, Almaty: supplier order for the week"
    draw.text((left, y), title, font=ImageFont.truetype(str(TIMES_BOLD), px(14, dpi)), fill=0)
    y += px(14, dpi) * 2
    lines = [title]
    for pt in (10, 9, 8):
        font = ImageFont.truetype(str(TIMES), px(pt, dpi))
        for _ in range(12):
            text = sentence(rng, font, width, draw)
            draw.text((left, y), text, font=font, fill=25)
            y += round(px(pt, dpi) * 1.25)
            lines.append(text)
        y += px(pt, dpi)
    return encode(_photographed(page, size, seed), "JPEG", quality=88), lines


def _photographed(page, size, seed):
    w, h = size
    nr = np.random.default_rng(seed)
    bg = np.zeros((h, w, 3), np.float32)
    gx, gy = np.linspace(0, 1, w)[None, :, None], np.linspace(0, 1, h)[:, None, None]
    bg[:] = np.array([120, 92, 66], np.float32) * (0.85 + 0.25 * gx) * (0.9 + 0.1 * gy)
    bg += nr.normal(0, 8, bg.shape).astype(np.float32)
    canvas = Image.fromarray(np.clip(bg, 0, 255).astype(np.uint8))
    ph = 0.9 * h
    pw = 2480 * ph / 3508
    cx, cy = w / 2, h / 2
    dst = [(cx - pw / 2 + 60, cy - ph / 2 + 10), (cx + pw / 2 - 40, cy - ph / 2 + 35),
           (cx + pw / 2 + 25, cy + ph / 2 - 5), (cx - pw / 2 - 20, cy + ph / 2 - 20)]
    src = [(0, 0), (2480, 0), (2480, 3508), (0, 3508)]
    rows, target = [], []
    for (x, y), (u, v) in zip(dst, src):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        target += [u, v]
    coeffs = np.linalg.solve(np.array(rows, float), np.array(target, float)).tolist()
    warped = page.convert("RGB").transform(size, Image.PERSPECTIVE, coeffs, Image.BICUBIC, fillcolor=(0, 0, 0))
    mask = Image.new("L", page.size, 255).transform(size, Image.PERSPECTIVE, coeffs, Image.BICUBIC, fillcolor=0)
    canvas.paste(warped, (0, 0), mask)
    arr = np.asarray(canvas).astype(np.float32)
    light = (0.78 + 0.22 * np.exp(-(((np.arange(w)[None, :] - w * 0.4) / (w * 0.6)) ** 2
                                    + ((np.arange(h)[:, None] - h * 0.35) / (h * 0.7)) ** 2)))[..., None]
    arr = arr * light * np.array([1.0, 0.97, 0.9]) + nr.normal(0, 5, arr.shape)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.3))


def blank_photo(size=(3024, 4032)):
    """A photo of a bare wall: a gentle gradient and noise, no text. Returns the JPEG."""
    w, h = size
    nr = np.random.default_rng(4)
    grad = np.linspace(110, 150, w, dtype=np.float32)[None, :, None] * np.ones((h, 1, 3), np.float32)
    arr = grad * np.array([1.0, 0.95, 0.88]) + nr.normal(0, 4, grad.shape)
    return encode(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)), "JPEG", quality=85)


KAZAKH = ["Дәурен Әлжановтың наубайханасы, Алматы", "Жеткізушіге тапсырыс № 2417, дүйсенбі",
          "Бидай ұны, бірінші сұрып: 25 кг", "Қант құмы: 10 кг, құрғақ ашытқы: 2 кг",
          "Күнбағыс майы: 5 литр, сары май: 8 кг", "Жеткізу күні: дүйсенбі, сағат тоғызға дейін",
          "Мекенжайы: Абылай хан даңғылы 112, екінші қабат", "Таңғы нан: 120 дана, бауырсақ: 300 дана",
          "Самса: 80 дана, құймақ ұнтағы: 4 кг", "Сүт: 20 литр, жұмыртқа: 360 дана",
          "Тұз: 3 кг, күнжіт: 1 кг, мейіз: 2 кг", "Сапасы тексерілді, ақаусыз қабылданды",
          "Жүргізуші: Нұрлан Сәрсенов, көлік 456 ҚАЗ 02", "Төлем аударыммен, үш жұмыс күні ішінде"]


def kazakh_scan():
    """A Kazakh A4 scan at 200 dpi (1654 x 2339), 11 pt lines with the letters ә ғ қ ң ө ұ ү і. Returns (PNG, lines)."""
    page = Image.new("L", (1654, 2339), 255)
    draw = ImageDraw.Draw(page)
    y = 160
    for i, text in enumerate(KAZAKH):
        font = ImageFont.truetype(str(ARIAL if i % 3 else TIMES), px(11, 200))
        draw.text((160, y), text, font=font, fill=15)
        y += round(px(11, 200) * 1.6)
    return encode(noisy(page, 8, 5, 0.6), "PNG"), list(KAZAKH)


def strip(width=1734, height=15, text="Dauren Alzhanov bakery order No.2417 delivered on Monday morning, supplier checked"):
    """A strip of text with its characters running over the right and bottom edges. Returns (PNG, text)."""
    image = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(ARIAL), 17)
    x = 0
    while x < width + 40:
        draw.text((x, -2), text, font=font, fill=0)
        x += round(draw.textlength(text + "   ", font=font))
    return encode(image, "PNG"), text


def tiff(pages, *, noise=0.0):
    """A multi-page TIFF of scans (1224 x 1584), each with a title and 24 lines of 11 pt. Returns (TIFF, lines by page)."""
    rng = random.Random(1600 + pages)
    frames, lines = [], []
    for number in range(1, pages + 1):
        page = Image.new("L", (1224, 1584), 255)
        draw = ImageDraw.Draw(page)
        y = 120
        title = f"Alzhanov Bakery delivery sheet page {number}"
        draw.text((120, y), title, font=ImageFont.truetype(str(TIMES), px(12, 144)), fill=20)
        y += px(12, 144) * 2
        mine = [title]
        font = ImageFont.truetype(str(TIMES), px(11, 144))
        for _ in range(24):
            text = sentence(rng, font, 1224 - 240, draw)
            draw.text((120, y), text, font=font, fill=20)
            y += round(px(11, 144) * 1.4)
            mine.append(text)
        frames.append(noisy(page.rotate(0.4, resample=Image.BICUBIC, fillcolor=255), noise, number))
        lines.append(mine)
    return encode(frames[0], "TIFF", save_all=True, append_images=frames[1:], compression="tiff_deflate"), lines


def small_pages(count, size=(120, 80)):
    """A TIFF of `count` small pages that differ from each other (stubbed workers read them, no OCR runs)."""
    frames = [Image.new("RGB", size, (10 + 3 * i, 40, 60)) for i in range(count)]
    return encode(frames[0], "TIFF", save_all=True, append_images=frames[1:])


WORD = re.compile(r"[\w][\w.,:№-]*[\w]|[\w]", re.U)


def words(text):
    return [t.strip(".,:") for t in WORD.findall(unicodedata.normalize("NFC", text))]


def body_of(markdown):
    if markdown.startswith("---") and "\n---\n" in markdown:
        markdown = markdown.split("\n---\n", 1)[1]
    markdown = re.sub(r"<[^>]+>", " ", markdown).replace("\\", "")
    return re.sub(r"^#+ .*$", " ", markdown, flags=re.M)


def word_share(markdown, lines):
    """The share of the invented words the note returns, in order (each word counted once)."""
    got = words(body_of(markdown))
    truth = [w for line in lines for w in words(line)]
    hit = 0
    for block in SequenceMatcher(None, truth, got, autojunk=False).get_matching_blocks():
        hit += block.size
    return hit / len(truth)
