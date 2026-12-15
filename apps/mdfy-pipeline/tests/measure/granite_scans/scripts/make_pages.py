"""Invented Cyrillic test pages (persona Dauren Alzhanov). Writes PDFs and reference texts."""
import io, json, random, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"
W, H = 1654, 2339  # A4 at 200 dpi

RU = [
    "Протокол встречи от 14 октября 2026 года",
    "Участники: Даурен Альжанов, Айгерим Сапарова, Тимур Касымов.",
    "Даурен рассказал о ходе подготовки годового отчёта фонда.",
    "Черновик раздела о расходах будет готов к пятнице, 17 октября.",
    "Айгерим попросила сверить суммы по договорам аренды склада.",
    "Решили перенести встречу с подрядчиком на следующую неделю.",
    "Тимур отвечает за переговоры о поставке оборудования в Шымкент.",
    "Бюджет закупки не должен превышать 4 200 000 тенге.",
    "Следующая встреча назначена на вторник в 10:30 в переговорной.",
    "Вопросы по налоговой отчётности обсудим отдельно с бухгалтером.",
    "Протокол составил Даурен Альжанов, проверила Айгерим Сапарова.",
]
MIX = [
    "Заметки Даурена о переходе на Knowledge OS",
    "Сервер Mac Studio принимает файлы PDF, DOCX и XLSX.",
    "Поиск работает через API на порту 8100, ответ в формате JSON.",
    "Модель Qwen3 строит embeddings, а reranker уточняет выдачу.",
    "Письмо отправить на адрес dauren@example.com до среды.",
    "Версия сборки v0.4.2, ветка main, тест прошёл в CI.",
    "Даурен проверит экспорт в Markdown и Obsidian vault.",
    "Отчёт Q3 приложить к задаче MAR-217 в Linear.",
]
KK = [
    "Даурен Әлжановтың жұмыс жоспары",
    "Дүйсенбі күні қойма бойынша есепті дайындау керек.",
    "Сейсенбіде мердігермен кездесу өтеді, сағат онда.",
    "Бюджет жобасын қаржы бөліміне жіберу қажет.",
    "Жаңа құрылғылар Шымкентке жұма күні жеткізіледі.",
    "Барлық құжаттар жиналғаннан кейін есеп бекітіледі.",
    "Келесі айда қызметкерлерге оқу курсы ұйымдастырылады.",
]
TABLE_HEAD = ["№", "Статья расходов", "План, тенге", "Факт, тенге"]
TABLE = [
    ["1", "Аренда склада", "1 200 000", "1 180 000"],
    ["2", "Оборудование", "2 500 000", "2 640 000"],
    ["3", "Транспорт", "320 000", "295 500"],
    ["4", "Связь и интернет", "48 000", "48 000"],
    ["5", "Обучение сотрудников", "150 000", "0"],
    ["", "Итого", "4 218 000", "4 163 500"],
]


def page():
    p = Image.new("L", (W, H), 250)
    return p, ImageDraw.Draw(p)


def lines_page(lines, size=38, step=78):
    p, d = page(); f = ImageFont.truetype(FONT, size)
    for i, line in enumerate(lines):
        d.text((140, 200 + step * i), line, font=f if i else ImageFont.truetype(FONT, size + 8), fill=25)
    return p


def table_page():
    p, d = page(); f = ImageFont.truetype(FONT, 34); t = ImageFont.truetype(FONT, 44)
    title = "Смета расходов фонда на четвёртый квартал 2026 года"
    d.text((140, 180), title, font=t, fill=25)
    cols = [140, 230, 820, 1120, 1480]; y0, rh = 300, 80
    rows = [TABLE_HEAD] + TABLE
    for r, row in enumerate(rows):
        y = y0 + r * rh
        for c, cell in enumerate(row):
            d.text((cols[c] + 15, y + 20), cell, font=f, fill=25)
    for r in range(len(rows) + 1):
        d.line((cols[0], y0 + r * rh, cols[-1], y0 + r * rh), fill=40, width=3)
    for x in cols:
        d.line((x, y0, x, y0 + len(rows) * rh), fill=40, width=3)
    note = "Составил: Даурен Альжанов. Перерасход по оборудованию согласован."
    d.text((140, y0 + len(rows) * rh + 60), note, font=f, fill=25)
    ref = [title] + [" ".join(c for c in row if c) for row in rows] + [note]
    return p, ref


def poor(p):
    rnd = random.Random(7)
    p = p.rotate(1.2, resample=Image.BICUBIC, fillcolor=235, expand=False)
    p = p.point(lambda v: 90 + v * 0.55)  # low contrast, grey paper
    p = p.resize((W * 150 // 200, H * 150 // 200), Image.BILINEAR).filter(ImageFilter.GaussianBlur(1.1))
    px = p.load()
    for _ in range(60000):
        x, y = rnd.randrange(p.width), rnd.randrange(p.height)
        px[x, y] = max(0, min(255, px[x, y] + rnd.randint(-70, 70)))
    buf = io.BytesIO(); p.save(buf, "JPEG", quality=35); buf.seek(0)
    return Image.open(buf).convert("L"), 150


def save(name, img, ref, dpi=200):
    img.save(OUT / f"{name}.pdf", "PDF", resolution=dpi)
    (OUT / f"{name}.txt").write_text("\n".join(ref) + "\n", encoding="utf-8")


save("ru-plain", lines_page(RU), RU)
tp, tref = table_page(); save("ru-table", tp, tref)
pp, dpi = poor(lines_page(RU)); save("ru-poor", pp, RU, dpi)
save("mix", lines_page(MIX), MIX)
save("kk", lines_page(KK), KK)
print(json.dumps(sorted(x.name for x in OUT.iterdir())))


def very_poor(p):
    rnd = random.Random(11)
    p = p.rotate(-2.6, resample=Image.BICUBIC, fillcolor=215, expand=False)
    p = p.point(lambda v: 120 + v * 0.42)
    p = p.resize((W * 100 // 200, H * 100 // 200), Image.BILINEAR).filter(ImageFilter.GaussianBlur(0.9))
    px = p.load()
    for _ in range(45000):
        x, y = rnd.randrange(p.width), rnd.randrange(p.height)
        px[x, y] = max(0, min(255, px[x, y] + rnd.randint(-90, 90)))
    buf = io.BytesIO(); p.save(buf, "JPEG", quality=20); buf.seek(0)
    return Image.open(buf).convert("L")


DENSE_L = RU[1:] + ["Дополнение: смета утверждена без изменений, отчёт сдан в срок."]
DENSE_R = KK[1:] + MIX[1:5]


def dense_page():
    p, d = page(); f = ImageFont.truetype(FONT, 22); t = ImageFont.truetype(FONT, 30)
    title = "Сводка за неделю: протокол, план и заметки"
    d.text((120, 120), title, font=t, fill=25)
    import textwrap
    ref = [title]
    for x, col in ((120, DENSE_L), (870, DENSE_R)):
        y = 200
        for para in col:
            for line in textwrap.wrap(para, 52):
                d.text((x, y), line, font=f, fill=25); y += 32
            y += 14
        ref += col
    return p, ref


save("ru-verypoor", very_poor(lines_page(RU)), RU, 100)
dp, dref = dense_page(); save("dense", dp, dref)
print("added")
