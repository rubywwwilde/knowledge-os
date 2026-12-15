"""Part 8 pages of SPEC-115 (invented, persona Dauren Alzhanov). argv: pages_dir scratch_dir
Writes the new pages and their reference texts into pages_dir, the intermediate scan PNGs and the multi-page spec
(multi.json, read by make_multi.swift) into scratch_dir, and meta.json (language lines, tables, expected Kazakh-bearing
flag) for the whole set into pages_dir. Existing pages are not touched."""
import io, json, math, random, re, sys, textwrap
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(sys.argv[1]); SCR = Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True); SCR.mkdir(parents=True, exist_ok=True)
SUP = "/System/Library/Fonts/Supplemental/"
W, H = 1654, 2339  # A4 at 200 dpi
ARIAL = SUP + "Arial.ttf"

FAMILIES = {  # regular, bold, italic, bold italic
    "serif": ["Times New Roman.ttf", "Times New Roman Bold.ttf", "Times New Roman Italic.ttf", "Times New Roman Bold Italic.ttf"],
    "mono": ["Courier New.ttf", "Courier New Bold.ttf", "Courier New Italic.ttf", "Courier New Bold Italic.ttf"],
    "narrow": ["Arial Narrow.ttf", "Arial Narrow Bold.ttf", "Arial Narrow Italic.ttf", "Arial Narrow Bold Italic.ttf"],
    "sans": ["Arial.ttf", "Arial Bold.ttf", "Arial Italic.ttf", "Arial Bold Italic.ttf"],
}


def blank_page(shade=250):
    p = Image.new("L", (W, H), shade)
    return p, ImageDraw.Draw(p)


# ---------- styled text: **bold**, *italic*, ***both*** on a word -------------
def parse_word(w):
    m = re.match(r"^(\*{1,3})(.+?)(\*{1,3})([.,;:!?»)]*)$", w)
    if not m:
        return w, 0
    n = len(m.group(1))
    return m.group(2) + m.group(4), {1: 2, 2: 1, 3: 3}[n]  # style index: 0 regular 1 bold 2 italic 3 bold italic


def styled_page(paras, family, px, width_px=None, left=140, top=170, gap=0.45, title=None):
    fonts = [ImageFont.truetype(SUP + f, px) for f in FAMILIES[family]]
    tfont = ImageFont.truetype(SUP + FAMILIES[family][1], int(px * 1.5))
    p, d = blank_page(); y = top; ref = []
    width_px = width_px or (W - 2 * left)
    if title:
        d.text((left, y), title, font=tfont, fill=25); y += int(px * 2.6); ref.append(title)
    space = d.textlength(" ", font=fonts[0]); lh = int(px * 1.38)
    for para in paras:
        words = [parse_word(w) for w in para.split()]
        ref.append(" ".join(w for w, _ in words))
        x = left
        for w, st in words:
            wl = d.textlength(w, font=fonts[st])
            if x + wl > left + width_px:
                x = left; y += lh
            d.text((x, y), w, font=fonts[st], fill=25); x += wl + space
        y += lh + int(px * gap * 2)
    return p, ref


def simple_lines(lines, size=34, step=64, left=140, top=200, title_extra=8):
    p, d = blank_page(); f = ImageFont.truetype(ARIAL, size)
    for i, line in enumerate(lines):
        d.text((left, top + step * i), line, font=f if i else ImageFont.truetype(ARIAL, size + title_extra), fill=25)
    return p


def wrapped(paras, size, step, wrap, left=130, top=160):
    p, d = blank_page(); f = ImageFont.truetype(ARIAL, size); t = ImageFont.truetype(ARIAL, size + 8); y = top
    for i, para in enumerate(paras):
        for line in textwrap.wrap(para, wrap) if i else [para]:
            d.text((left, y), line, font=f if i else t, fill=25); y += step
        y += step // 3
    return p


def save_pdf(name, img, ref, dpi=200):
    img.save(OUT / f"{name}.pdf", "PDF", resolution=dpi)
    (OUT / f"{name}.txt").write_text("\n".join(ref) + "\n", encoding="utf-8")


meta = {}

# ---------- serif / mono / narrow: one text, 9 pt, bold and italic words ------
FACE_TITLE = "Памятка по хранению документов фонда"
FACE_TEXT = [
    "Все **договоры** и акты хранятся в *сканированном* виде в общей папке отдела, а бумажные оригиналы передаются в архив "
    "не позднее пятого числа следующего месяца.",
    "Ответственный за архив, Даурен Альжанов, ведёт **журнал** выдачи и проверяет его *каждую* пятницу. Любой сотрудник может "
    "запросить копию документа, если укажет номер договора и цель обращения.",
    "Счета на оплату принимаются до 15:00. Платёжные поручения на сумму свыше 500 000 тенге подписывают ***двое*** "
    "руководителей: директор фонда и главный бухгалтер Айгерим Сапарова.",
    "При смене подрядчика Тимур Касымов обязан передать **все** действующие соглашения, приложения и переписку по ним, "
    "а также *список* открытых вопросов на дату передачи.",
    "Срок хранения закупочной документации составляет **пять** лет, кадровых приказов — *семьдесят* пять лет. По истечении "
    "срока дела уничтожаются по акту, который подписывает комиссия из трёх человек.",
    "Вопросы по памятке направляйте на адрес **archive@example.org**. Ответ придёт в течение одного рабочего дня, "
    "а срочные просьбы можно передать лично в кабинет 214.",
]
for fam in ("serif", "mono", "narrow"):
    img, ref = styled_page(FACE_TEXT, fam, 25, title=FACE_TITLE)  # 9 pt at 200 dpi = 25 px
    save_pdf(fam, img, ref)

# ---------- photo --------------------------------------------------------------
PHOTO = [
    "Письмо о переносе сроков поставки",
    "Уважаемые коллеги! Сообщаем, что поставка серверного оборудования, запланированная на 20 ноября,",
    "переносится на 4 декабря по причине задержки таможенного оформления партии в порту.",
    "Просим вас учесть новые сроки при планировании работ по установке и настройке системы.",
    "Монтажную бригаду Даурен Альжанов предупредит дополнительно, а график обучения сотрудников",
    "Айгерим Сапарова пересмотрит до конца недели. Расходы на хранение партии берёт на себя поставщик.",
    "Если новые сроки вас не устраивают, свяжитесь с нами по телефону отдела закупок до вторника.",
    "Приносим извинения за доставленные неудобства и благодарим за понимание.",
    "С уважением, Тимур Касымов, руководитель направления закупок.",
]


def homography(src, dst):
    A = []; b = []
    for (x, y), (u, v) in zip(src, dst):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); b.append(u)
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y]); b.append(v)
    return np.linalg.solve(np.array(A, float), np.array(b, float))


def photograph(page_l, yaw_deg=10.0, pitch_deg=4.0, falloff=0.40, blur=1.3, seed=5):
    """Perspective warp by a camera model (yaw about the vertical axis, pitch about the horizontal one), light falling off
    by `falloff` from one side of the page to the other, slight blur; returns RGB at W x H."""
    rnd = np.random.default_rng(seed)
    yaw, pitch = math.radians(yaw_deg), math.radians(pitch_deg)
    corners = [(-W / 2, -H / 2), (W / 2, -H / 2), (W / 2, H / 2), (-W / 2, H / 2)]
    Ry = np.array([[math.cos(yaw), 0, math.sin(yaw)], [0, 1, 0], [-math.sin(yaw), 0, math.cos(yaw)]])
    Rx = np.array([[1, 0, 0], [0, math.cos(pitch), -math.sin(pitch)], [0, math.sin(pitch), math.cos(pitch)]])
    d = 2.2 * W; proj = []
    for x, y in corners:
        X = Rx @ Ry @ np.array([x, y, 0.0]); proj.append((d * X[0] / (X[2] + d), d * X[1] / (X[2] + d)))
    xs = [p[0] for p in proj]; ys = [p[1] for p in proj]
    s = 0.92 * min(W / (max(xs) - min(xs)), H / (max(ys) - min(ys)))
    dst = [(W / 2 + s * px, H / 2 + s * py) for px, py in proj]
    src = [(0, 0), (W, 0), (W, H), (0, H)]
    coeffs = homography(dst, src)  # output -> source, as PIL wants
    page = Image.merge("RGB", [page_l.point(lambda v, k=k: v * k) for k in (1.0, 0.97, 0.90)])  # warm paper
    out = page.transform((W, H), Image.PERSPECTIVE, tuple(coeffs), Image.BICUBIC, fillcolor=(58, 52, 46))
    a = np.asarray(out, dtype=np.float32)
    yy, xx = np.mgrid[0:H, 0:W]
    t = np.clip(0.85 * xx / W + 0.15 * yy / H, 0, 1)
    a *= (1 - falloff * t)[..., None]
    a += rnd.normal(0, 3.0, a.shape)
    img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(blur))
    return img, {"yaw_deg": yaw_deg, "pitch_deg": pitch_deg, "falloff": falloff, "blur_px": blur}


shot, photo_meta = photograph(wrapped(PHOTO, 36, 66, 70, left=140, top=200))
shot.save(OUT / "photo.jpg", "JPEG", quality=55)
Image.open(OUT / "photo.jpg").convert("RGB").save(OUT / "photo-pdf.pdf", "PDF", resolution=200)
for n in ("photo", "photo-pdf"):
    (OUT / f"{n}.txt").write_text("\n".join(PHOTO) + "\n", encoding="utf-8")
meta["_photo"] = photo_meta | {"jpeg_quality": 55}

# ---------- stamp ----------------------------------------------------------------
STAMP = [
    "Справка о выполнении договора",
    "Настоящей справкой подтверждаем, что общественный фонд выполнил обязательства по договору аренды склада",
    "в полном объёме и в установленные сроки. Претензий к арендатору у стороны арендодателя нет.",
    "Оплата за октябрь, ноябрь и декабрь внесена полностью, задолженности на дату выдачи справки не имеется.",
    "Помещение возвращено в состоянии, предусмотренном актом приёма-передачи, без видимых повреждений.",
    "Справка выдана для предъявления в налоговый орган и банк по месту требования заказчика.",
    "Руководитель фонда Даурен Альжанов, главный бухгалтер Айгерим Сапарова.",
    "Дата выдачи: 15 декабря 2026 года.",
]
STAMP_TEXT = ["ФОНД «СЕВЕР»", "ДЛЯ ДОКУМЕНТОВ", "ВЫДАНО"]
base = wrapped(STAMP, 36, 84, 72, left=140, top=220).convert("RGB")
ov = Image.new("RGBA", (W, H), (0, 0, 0, 0)); od = ImageDraw.Draw(ov)
cx, cy, R = 1180, 640, 215
blue = (30, 60, 190, 215)
od.ellipse((cx - R, cy - R, cx + R, cy + R), outline=blue, width=9)
od.ellipse((cx - R + 28, cy - R + 28, cx + R - 28, cy + R - 28), outline=blue, width=4)
sf = ImageFont.truetype(SUP + "Arial Bold.ttf", 40)
for i, s in enumerate(STAMP_TEXT):
    wl = od.textlength(s, font=sf); od.text((cx - wl / 2, cy - 60 + i * 62), s, font=sf, fill=blue)
ov = ov.rotate(12, center=(cx, cy), resample=Image.BICUBIC)
od = ImageDraw.Draw(ov)
pts = []  # signature scribble, three text lines high, across the left part of the text
for k in range(0, 121):
    t = k / 120; x = 300 + 640 * t
    y = 700 + 150 * math.sin(t * 9.5) * (1 - 0.35 * t) + 70 * math.sin(t * 23)
    pts.append((x, y))
od.line(pts, fill=(25, 50, 175, 230), width=6, joint="curve")
page = base.convert("RGBA"); page.alpha_composite(ov)
st = page.convert("RGB")
st = st.filter(ImageFilter.GaussianBlur(0.6))
st.save(OUT / "stamp.pdf", "PDF", resolution=200)
(OUT / "stamp.txt").write_text("\n".join(STAMP + STAMP_TEXT) + "\n", encoding="utf-8")

# ---------- Kazakh-bearing and Kazakh-free new pages -----------------------------------
RUK = [
    "Отчёт о ходе работ по складскому проекту за неделю",
    "Даурен Альжанов проверил наличие всех поступивших товаров и сверил их с накладными поставщика. Расхождений в количестве "
    "не обнаружено, однако две коробки с кабелем прибыли с повреждённой упаковкой, и по ним составлен отдельный акт.",
    "Айгерим Сапарова подготовила черновик договора аренды нового помещения. Условия обсуждались с владельцем здания в "
    "понедельник и в четверг. Основные вопросы касались срока аренды, порядка индексации платы и ответственности сторон за "
    "ремонт инженерных систем. Окончательная редакция будет согласована до конца месяца.",
    "Тимур Касымов провёл переговоры с двумя транспортными компаниями. Первая предложила более низкую цену, но не "
    "гарантирует сроки доставки в регионы. Вторая дороже на восемь процентов, зато готова подписать соглашение с "
    "фиксированным графиком и штрафами за задержку. Решение о выборе перевозчика примем после проверки отзывов.",
    "Жаңа құрылғылар жұма күні жеткізіледі, қажет құжаттар дайын.",
    "Бухгалтерия закрыла третий квартал и передала сводные данные руководителю. Общие расходы оказались ниже плана примерно "
    "на полтора процента, главным образом из-за экономии на связи и командировках. Перерасход по закупке оборудования "
    "объясняется ростом курса валюты и признан допустимым.",
    "На следующей неделе запланировано обучение сотрудников работе с новой системой учёта. Занятия пройдут в два потока, "
    "каждый продлится три часа. Участникам заранее отправят инструкцию и тестовые данные, чтобы они могли потренироваться "
    "до начала занятий и подготовить вопросы.",
    "Қаржы бөлімі есепті сәрсенбіде бекітеді.",
    "Отдельно отмечу вопрос безопасности хранения документов. Все договоры и акты теперь хранятся в сканированном виде, "
    "оригиналы убраны в сейф. Доступ к архиву имеют только три человека, и каждое обращение записывается в журнал. "
    "Проверку журнала проведём в конце квартала.",
    "В заключение перечислю задачи на ближайшие дни. Нужно закончить сверку остатков по второму складу, отправить "
    "поставщику уточнённую заявку на кабель и коммутаторы, подготовить презентацию для совета фонда и согласовать с "
    "юристом текст дополнительного соглашения. Каждую задачу закрепили за конкретным сотрудником и записали срок.",
    "Протокол составил Даурен Альжанов. Замечания и дополнения принимаются до пятницы. После этого документ будет разослан "
    "всем участникам проекта и размещён в общей папке команды вместе с приложениями и таблицами расчётов.",
]
RUK_KK = [4, 7]  # indexes of the two Kazakh lines in RUK
save_pdf("ru-kk-lines", wrapped(RUK, 27, 41, 95, left=120, top=120), RUK)

NAMES = [
    "Служебная записка о командировке",
    "Руководитель направления Даурен Әлжанов выезжает в командировку в город Қарағанды на три рабочих дня.",
    "Цель поездки: проверить состояние склада, сверить остатки с учётными данными и встретиться с представителями "
    "двух местных поставщиков. Сопровождать его будет Тимур Касымов, который подготовил перечень вопросов по "
    "договорам и сроку поставки оборудования.",
    "Расходы на проезд и проживание не превысят 180 000 тенге и будут оплачены из бюджета проекта. Авансовый отчёт "
    "Даурен представит в течение пяти дней после возвращения, приложив билеты, чеки и копию приказа.",
    "Во время отсутствия обязанности руководителя направления исполняет Айгерим Сапарова. Срочные вопросы просьба "
    "направлять ей по внутреннему телефону или в рабочий чат команды.",
]
save_pdf("ru-kk-names", wrapped(NAMES, 34, 50, 76), NAMES)

KKRU = [
    "Төлем туралы хабарлама",
    "ООО «Север» компаниясымен шарт № 47-Д бойынша 1 250 000 теңге төленді, НДС 12 % сомасы бөлек көрсетілген.",
    "Счёт-фактура 15 желтоқсанда жіберілді, ал накладная мен акт сверки сейсенбіге дейін қол қоюға беріледі.",
    "Қойма бойынша қалдық 340 дана, оның ішінде 48 коробка бүлінген қаптамамен келді.",
    "Бухгалтер Айгерим Сапарова ИП «Қасым» бойынша 87 500 теңге сомасындағы төлемді тексереді.",
    "Келесі есеп 30 желтоқсанда дайын болады, ал жылдық баланс қаңтардың 20-сына дейін бекітіледі.",
    "Барлық құжаттарды Даурен Әлжановқа электрондық поштамен жіберіңіздер.",
    "Қосымша: прайс-лист, спецификация және транспорттық накладная, жиыны 3 файл.",
]
save_pdf("kk-ru-mixed", wrapped(KKRU, 30, 46, 80), KKRU)

# ---------- no-text -------------------------------------------------------------------
rng = random.Random(3)
nt = Image.new("RGB", (1200, 1600)); a = np.zeros((1600, 1200, 3), np.uint8)
gy, gx = np.mgrid[0:1600, 0:1200]
a[..., 0] = (40 + 180 * gx / 1200).astype(np.uint8); a[..., 1] = (200 - 150 * gy / 1600).astype(np.uint8)
a[..., 2] = (90 + 100 * np.sin(gx / 160.0) ** 2).astype(np.uint8)
nt = Image.fromarray(a); d = ImageDraw.Draw(nt)
for _ in range(14):
    x0, y0 = rng.randrange(0, 1000), rng.randrange(0, 1400); sz = rng.randrange(80, 380)
    col = tuple(rng.randrange(0, 256) for _ in range(3)); k = rng.randrange(3)
    if k == 0: d.ellipse((x0, y0, x0 + sz, y0 + sz), fill=col)
    elif k == 1: d.rectangle((x0, y0, x0 + sz, y0 + sz // 2), outline=col, width=12)
    else: d.polygon([(x0, y0), (x0 + sz, y0 + sz // 3), (x0 + sz // 2, y0 + sz)], fill=col)
nt.save(OUT / "no-text.png")
(OUT / "no-text.txt").write_text("", encoding="utf-8")

# ---------- multi: six pages --------------------------------------------------------------
M1 = ["Памятка для новых сотрудников",
      "Добро пожаловать в команду. В первый день вы получите",
      "пропуск и рабочий ноутбук. Наставником назначен Даурен",
      "Альжанов, он покажет рабочее место и познакомит с коллегами.",
      "Рабочий день начинается в 9:00 и заканчивается в 18:00,",
      "обед с 13:00 до 14:00. Отпуск оформляется заявлением",
      "не позднее чем за две недели. Вопросы по оплате труда",
      "направляйте Айгерим Сапаровой."]
M2_TEXT = ["Приложение к памятке", "Схема размещения склада приведена ниже,", "пожалуйста, ознакомьтесь с ней до начала работы."]
M2_PIC = ["Секция А: электроника и кабели", "Секция Б: канцелярские товары", "Секция В: упаковка и паллеты", "Выход на погрузочную рампу слева"]
M3 = ["Протокол инвентаризации склада", "Инвентаризация проведена 28 ноября комиссией из трёх человек.",
      "Проверено 412 позиций, расхождений между учётом и фактом не выявлено.",
      "Две коробки с кабелем списаны по акту как повреждённые при перевозке.",
      "Излишки не обнаружены, недостача по итогам проверки отсутствует.",
      "Председатель комиссии Тимур Касымов, члены комиссии Даурен Альжанов и Айгерим Сапарова."]
M4_TITLE = "Остатки на складе на конец ноября"
M4_HEAD = ["№", "Наименование", "Количество", "Сумма, тенге"]
M4 = [["1", "Кабель витая пара", "120", "384 000"], ["2", "Коммутатор", "14", "910 000"], ["3", "Источник питания", "36", "252 000"],
      ["4", "Монтажный шкаф", "5", "675 000"], ["5", "Патч-корд", "310", "93 000"], ["", "Итого", "485", "2 314 000"]]
M4_NOTE = "Проверил: Даурен Альжанов. Остатки сверены с учётными данными."
M5 = ["Заметки по итогам недели", "На неделе завершена приёмка партии серверного оборудования.",
      "Монтаж стоек начнётся в понедельник, бригада подтвердила выезд на девять утра.",
      "Айгерим Сапарова уточнила смету и сократила расходы на транспорт на десять процентов.",
      "Обучение сотрудников назначено на четверг, программа отправлена участникам по почте.",
      "Следующее совещание состоится во вторник в 10:30, повестка будет разослана заранее."]


def table_img(title, head, rows, note):
    p, d = blank_page(); f = ImageFont.truetype(ARIAL, 34); t = ImageFont.truetype(ARIAL, 44)
    d.text((140, 180), title, font=t, fill=25)
    cols = [140, 230, 820, 1120, 1480]; y0, rh = 300, 80
    allrows = [head] + rows
    for r, row in enumerate(allrows):
        for c, cell in enumerate(row):
            d.text((cols[c] + 15, y0 + r * rh + 20), cell, font=f, fill=25)
    for r in range(len(allrows) + 1):
        d.line((cols[0], y0 + r * rh, cols[-1], y0 + r * rh), fill=40, width=3)
    for x in cols:
        d.line((x, y0, x, y0 + len(allrows) * rh), fill=40, width=3)
    d.text((140, y0 + len(allrows) * rh + 60), note, font=f, fill=25)
    ref = [title] + [" ".join(c for c in row if c) for row in allrows] + [note]
    return p, ref


def scanned(img, seed, rot, q):
    rnd = random.Random(seed)
    img = img.rotate(rot, resample=Image.BICUBIC, fillcolor=240)
    px = img.load()
    for _ in range(40000):
        x, y = rnd.randrange(img.width), rnd.randrange(img.height)
        px[x, y] = max(0, min(255, px[x, y] + rnd.randint(-14, 14)))
    buf = io.BytesIO(); img.save(buf, "JPEG", quality=q); buf.seek(0)
    return Image.open(buf).convert("L")


s3 = scanned(wrapped(M3, 34, 62, 76, left=140, top=200), 21, 0.5, 70)
t4, ref4 = table_img(M4_TITLE, M4_HEAD, M4, M4_NOTE); s4 = scanned(t4, 22, -0.4, 70)
s5 = scanned(wrapped(M5, 34, 62, 76, left=140, top=200), 23, 0.8, 60)
s6 = scanned(blank_page(248)[0], 24, 0.3, 70)
pic = Image.new("L", (1000, 330), 250); pd = ImageDraw.Draw(pic); pf = ImageFont.truetype(ARIAL, 36)
for i, s in enumerate(M2_PIC): pd.text((30, 25 + 75 * i), s, font=pf, fill=25)
pic.save(SCR / "multi-p2-picture.png"); s3.save(SCR / "multi-p3.png"); s4.save(SCR / "multi-p4.png")
s5.save(SCR / "multi-p5.png"); s6.save(SCR / "multi-p6.png")
mrefs = {1: M1, 2: M2_TEXT + M2_PIC, 3: M3, 4: ref4, 5: M5, 6: []}
for k, ref in mrefs.items():
    (OUT / f"multi-p{k}.txt").write_text(("\n".join(ref) + "\n") if ref else "", encoding="utf-8")
spec = {"pt_width": 595.0, "pt_height": 842.0, "pages": [
    {"type": "text", "font": "ArialMT", "size": 13, "x": 50, "y": 90, "step": 28, "lines": M1},
    {"type": "mixed", "font": "ArialMT", "size": 13, "x": 50, "y": 90, "step": 28, "lines": M2_TEXT,
     "image": "multi-p2-picture.png", "ix": 50, "iy": 170, "iw": 360, "ih": 119},
    {"type": "image", "image": "multi-p3.png"}, {"type": "image", "image": "multi-p4.png"},
    {"type": "image", "image": "multi-p5.png"}, {"type": "image", "image": "multi-p6.png"}]}
(SCR / "multi.json").write_text(json.dumps(spec, ensure_ascii=False))

# ---------- meta for the whole set --------------------------------------------------------------
def nl(name): return len([l for l in (OUT / f"{name}.txt").read_text(encoding="utf-8").splitlines()])
KKSET = {"kk": list(range(7)), "kk-small": list(range(11)), "dense": list(range(12, 18)), "ru-kk-mix": [2, 4, 6],
         "ru-kk-lines": RUK_KK, "kk-ru-mixed": list(range(8))}
tables = {"ru-table": [["No", "Статья расходов", "План, тенге", "Факт, тенге"], ["1", "Аренда склада", "1 200 000", "1 180 000"],
          ["2", "Оборудование", "2 500 000", "2 640 000"], ["3", "Транспорт", "320 000", "295 500"],
          ["4", "Связь и интернет", "48 000", "48 000"], ["5", "Обучение сотрудников", "150 000", "0"],
          ["", "Итого", "4 218 000", "4 163 500"]],
          "multi-p4": [["No"] + M4_HEAD[1:]] + M4}
meta["pages"] = {"kk_lines": KKSET, "tables": tables,
                 "expected_kazakh_bearing": ["kk", "kk-small", "dense", "ru-kk-mix", "ru-kk-lines", "kk-ru-mixed"]}
(OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
print(json.dumps(sorted(p.name for p in OUT.iterdir())))
ruw = sum(len(re.findall(r"[^\W_]+", l)) for i, l in enumerate(RUK) if i not in RUK_KK)
print("ru-kk-lines Russian words:", ruw)
