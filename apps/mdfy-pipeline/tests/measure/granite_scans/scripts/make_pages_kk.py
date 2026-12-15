"""Two more invented pages for the Kazakh question (persona Dauren Alzhanov): Kazakh small print, Russian/Kazakh mixed."""
import sys, textwrap
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"
W, H = 1654, 2339

KK_SMALL = [
    "Даурен Әлжановтың апталық есебі",
    "Дүйсенбі күні қоймадағы барлық тауарлар қайта саналды, жетіспеушілік табылған жоқ.",
    "Сейсенбіде мердігермен кездесу өтті, жаңа келісімшарттың жобасы талқыланды.",
    "Сәрсенбі күні қаржы бөліміне бюджеттің түзетілген нұсқасы жіберілді.",
    "Бейсенбіде Шымкенттегі филиалдың қызметкерлеріне оқу курсы ұйымдастырылды.",
    "Жұма күні жаңа құрылғылар жеткізілді, олардың бәрі тексеруден өтті.",
    "Келесі аптада салық есептілігі бойынша кеңес өткізу жоспарланып отыр.",
    "Көлік шығындары өткен аймен салыстырғанда он бес пайызға азайды.",
    "Ұйымның жылдық есебі желтоқсанның соңына дейін дайын болуы керек.",
    "Қызметкерлердің демалыс кестесі қаңтар айына бекітілді.",
    "Барлық сұрақтар бойынша Даурен Әлжановқа хабарласуға болады.",
]
MIXED = [
    ("Отчёт Даурена Альжанова за неделю", "ru"),
    ("Склад пересчитан полностью, недостачи не обнаружено, акт подписан.", "ru"),
    ("Мердігермен кездесу өтті, жаңа келісімшарттың жобасы талқыланды.", "kk"),
    ("Бюджет на оборудование согласован с финансовым отделом без изменений.", "ru"),
    ("Шымкенттегі филиалдың қызметкерлеріне оқу курсы ұйымдастырылды.", "kk"),
    ("Налоговую отчётность обсудим отдельно на следующей неделе.", "ru"),
    ("Жаңа құрылғылар жеткізілді, олардың бәрі тексеруден өтті.", "kk"),
    ("Протокол составил Даурен Альжанов, проверила Айгерим Сапарова.", "ru"),
]


def render(lines, size, step, wrap):
    p = Image.new("L", (W, H), 250); d = ImageDraw.Draw(p)
    f = ImageFont.truetype(FONT, size); t = ImageFont.truetype(FONT, size + 8)
    y = 160
    for i, para in enumerate(lines):
        for line in textwrap.wrap(para, wrap) if i else [para]:
            d.text((130, y), line, font=f if i else t, fill=25); y += step
        y += step // 3
    return p


def save(name, img, ref):
    img.save(OUT / f"{name}.pdf", "PDF", resolution=200)
    (OUT / f"{name}.txt").write_text("\n".join(ref) + "\n", encoding="utf-8")


save("kk-small", render(KK_SMALL, 22, 32, 110), KK_SMALL)
save("ru-kk-mix", render([t for t, _ in MIXED], 30, 46, 80), [t for t, _ in MIXED])
print("ok")
