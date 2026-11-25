"""Invented texts and one wordless figure for the language-of-the-readings fixtures (SPEC-015, SPEC-016, SPEC-019).

The writers of the DOCX, PPTX and XLSX fixtures share them. `RU`, `EN` and `SHORT` are measured with the module's
`language_hint`: `ru` (367 letters), `en` (381 letters) and no hint (125 letters). A writer calls `assert_hint` for
every text it writes and refuses to write a fixture whose hint differs from the one stated.
"""

import io
import re

RU = ("Отдел снабжения подготовил короткий отчёт о работе склада за осень. Мы видим, что поставки "
      "шли без задержек, а новые стеллажи помогли быстрее находить товары. Этот рисунок показывает "
      "схему движения грузов между зонами приёмки, хранения и отгрузки. Сотрудники отметили, что "
      "освещение в дальней части стало лучше, и предложили повесить таблички с номерами рядов. "
      "Следующий шаг мы обсудим на встрече в пятницу, когда будут готовы цифры за ноябрь.")
EN = ("The supply team prepared a short report on the work of the warehouse in the autumn. Deliveries "
      "arrived without delay, and the new shelves helped staff find goods faster. The figure shows the "
      "flow of goods between the receiving, storage and dispatch areas. The staff noted that the lighting "
      "in the far part of the hall improved and proposed signs with the numbers of the rows. We will discuss "
      "the next step at the meeting on Friday, when the figures for November are ready.")
SHORT = RU[:150]


def paragraphs(text):
    """The three paragraphs of a long text: sentences 1-2, 3-4 and 5."""
    sentences = re.split(r"(?<=\.) ", text)
    return [" ".join(sentences[0:2]), " ".join(sentences[2:4]), " ".join(sentences[4:])]


def assert_hint(label, text, expected):
    """Refuse a fixture whose text does not give the hint stated for it."""
    from memory_os.language import language_hint
    found = language_hint(text)
    if found != expected:
        raise SystemExit(f"fixture {label}: language_hint is {found!r}, stated {expected!r}")


def letters(text):
    from memory_os.language import measure
    counts = measure(text)
    return counts["cyrillic_letters"], counts["latin_letters"]


def wordless_png():
    """An invented flow drawing that holds only the letters a-h, S, K and V (boxes, a circle, two diamonds)."""
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.load_default(size=40)
    image = Image.new("RGB", (720, 420), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.ellipse((20, 150, 100, 230), outline=(0, 0, 0), width=5)
    draw.text((46, 168), "S", font=font, fill=(0, 0, 0))
    for index, letter in enumerate("abcdefgh"):
        x, y = 140 + (index % 4) * 140, 30 + (index // 4) * 200
        draw.rectangle((x, y, x + 100, y + 80), outline=(0, 0, 0), width=5)
        draw.text((x + 38, y + 18), letter, font=font, fill=(0, 0, 0))
        if index % 4 != 3:
            draw.line((x + 104, y + 40, x + 136, y + 40), fill=(0, 0, 0), width=5)
    draw.polygon([(640, 120), (690, 160), (640, 200), (590, 160)], outline=(0, 0, 0), width=5)
    draw.text((628, 142), "K", font=font, fill=(0, 0, 0))
    draw.polygon([(640, 300), (690, 340), (640, 380), (590, 340)], outline=(0, 0, 0), width=5)
    draw.text((628, 322), "V", font=font, fill=(0, 0, 0))
    draw.line((100, 190, 136, 70), fill=(0, 0, 0), width=5)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def second_wordless_png():
    """A second, different wordless drawing: the same letters on other shapes."""
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.load_default(size=40)
    image = Image.new("RGB", (640, 360), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    for index, letter in enumerate("SKVabcdefgh"):
        x, y = 30 + (index % 6) * 100, 40 + (index // 6) * 150
        draw.ellipse((x, y, x + 80, y + 80), outline=(0, 0, 0), width=5)
        draw.text((x + 28, y + 18), letter, font=font, fill=(0, 0, 0))
    draw.line((60, 280, 580, 280), fill=(0, 0, 0), width=6)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()
