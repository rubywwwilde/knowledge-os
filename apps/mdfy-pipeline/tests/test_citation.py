"""Decode the original fragments from a separate worker, with no providers."""

from base64 import b64decode
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import wave
from zipfile import ZipFile

import pytest
from PIL import Image, ImageDraw

from memory_os import citation


def call(kind, data, words="", **kwargs):
    request = {"kind": kind, "source": words, "sent": words, "claim": words, "quotes": [], **kwargs}
    proc = subprocess.run([sys.executable, "-IB", str(Path(citation.__file__))],
                          input=json.dumps(request).encode() + b"\n" + data,
                          stdout=subprocess.PIPE, check=True, timeout=8)
    return json.loads(proc.stdout)


def docx(*paragraphs):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        body = "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in paragraphs)
        archive.writestr("word/document.xml",
                         '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         f'<w:body>{body}</w:body></w:document>')
    return data.getvalue()


def test_word_paragraph_after_move_and_ambiguity():
    text = "Перенести на 21 мая"
    for index in [0, 2]:
        paragraphs = ["Начало", "Обсуждение", "Конец"]
        paragraphs.insert(index, text)
        target = call("docx", docx(*paragraphs), text)
        assert target["paragraph"] == index+1 and target["text"] == text
    original = docx(text, "Пауза", text)
    answer = call("docx", original, text)
    assert answer["reason"] == "ambiguous" and [c["paragraph"] for c in answer["choices"]] == [1, 3]
    assert "text" not in answer
    assert call("docx", original, text, choice=2)["before"] == "Пауза"
    assert call("docx", original, text, choice=3)["reason"] == "invalid_choice"
    assert call("docx", original, text, sent="Начало")["reason"] == "no_witness"


def test_original_frame_requires_supported_location():
    data = BytesIO()
    first = Image.new("RGB", (14, 23), "red")
    second = Image.new("RGB", (14, 23), "blue")
    first.save(data, "TIFF", save_all=True, append_images=[second])
    original = data.getvalue()
    text = "Октябрь 2031"
    for n, color in [(1, (255, 0, 0)), (2, (0, 0, 255))]:
        target = call("image", original, text, frames=[{"number": n, "text": text}])
        assert target["number"] == n
        assert Image.open(BytesIO(b64decode(target["data"]))).convert("RGB").getpixel((8, 14)) == color
    frames = [{"number": n, "text": text} for n in [1, 2]]
    assert call("image", original, text, frames=frames)["reason"] == "ambiguous"
    assert call("image", original, text, frames=frames, choice=2)["number"] == 2
    assert call("image", original, text)["reason"] == "no_witness"


@pytest.mark.parametrize("number", [1, 2])
def test_scan_uses_only_the_matching_region(number):
    data = BytesIO()
    pages = [Image.new("RGB", (180, 240), "white") for _ in range(2)]
    ImageDraw.Draw(pages[number-1]).rectangle((35, 55, 68, 90), fill="navy")
    pages[0].save(data, "PDF", save_all=True, append_images=pages[1:], resolution=72)
    text = "Сумма 67 тысяч"
    extent = {"offset": 180, "bytes": len(text.encode())}
    box = {"origin": "top_left", "unit": "pt", "pageWidth": 180, "pageHeight": 240,
           "left": 26, "right": 80, "top": 44, "bottom": 100}
    location = {"kind": "page", "number": number, "bbox": box, "sourceRange": extent}
    args = {"sourceRange": extent, "locations": [location]}
    target = call("pdf", data.getvalue(), text, **args)
    assert target["number"] == number and target["bbox"] == box
    crop = Image.open(BytesIO(b64decode(target["data"])))
    assert crop.size == (135, 140)
    assert crop.getpixel((65, 70))[2] > crop.getpixel((65, 70))[0] + 60
    assert call("pdf", data.getvalue(), text, sourceRange=extent)["reason"] == "missing_geometry"
    assert call("pdf", data.getvalue(), text, sourceRange={**extent, "offset": 179},
                locations=[location])["reason"] == "missing_geometry"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
@pytest.mark.parametrize("start", [200, 650])
def test_audio_matches_original_samples(start):
    source = BytesIO()
    samples = b"\x00\x00" * 16 * start + b"\x05\x21" * 1600 + b"\x00\x00" * 4000
    with wave.open(source, "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(samples)
    target = call("media", source.getvalue(), segment=3, startMs=start, endMs=start+100, audioStream=0)
    assert target["startMs"] == start and target["endMs"] == start+100
    with wave.open(BytesIO(b64decode(target["data"])), "rb") as clip:
        assert clip.readframes(2400) == samples[32*start:32*(start+100)]


def paged(count, hits, claim):
    from test_pdf_routes import fixture_pdf, text
    return fixture_pdf([text(claim.encode() if n in hits else b"Standing order")
                        for n in range(1, count + 1)])


def test_long_document_finds_all_candidates_before_opening_any():
    claim = "Shipment postponed"
    pdf = paged(71, {12, 67}, claim)
    assert call("pdf", paged(68, {68}, claim), claim)["number"] == 68
    assert call("pdf", paged(53, {19}, claim), claim)["number"] == 19
    ambiguous = call("pdf", pdf, claim)
    assert ambiguous["reason"] == "ambiguous" and "data" not in ambiguous
    assert [x["number"] for x in ambiguous["choices"]] == [12, 67]
    assert call("pdf", pdf, claim, choice=2)["number"] == 67
    assert call("pdf", pdf, claim, choice=3)["reason"] == "invalid_choice"
    assert call("pdf", pdf, claim, page={"first": 13, "last": 71})["number"] == 67
    assert call("pdf", pdf, claim, page={"first": 13, "last": 40})["reason"] == "missing_geometry"
    assert call("pdf", pdf, claim, page={"first": 67, "last": 72})["reason"] == "invalid_location"
    assert call("pdf", pdf, "Standing order")["reason"] == "limit"


def test_matching_page_map_takes_precedence_over_a_duplicate_elsewhere():
    claim = "Order approved"
    data = paged(37, {2, 36}, claim)
    source = "Другая строка\n" + claim
    extent = {"offset": 270, "bytes": len(source.encode())}
    here = {"offset": 270 + len("Другая строка\n".encode()), "bytes": len(claim)}
    mapped = [{"kind": "page", "number": 2, "sourceRange": {"offset": 270, "bytes": 4}},
              {"kind": "page", "number": 36, "sourceRange": here}]
    target = call("pdf", data, claim, source=source, sourceRange=extent, locations=mapped)
    assert target["number"] == 36
    target = call("pdf", data, claim, source=source, sourceRange=extent,
                  locations=mapped, page={"first": 1, "last": 4})
    assert target["reason"] == "invalid_location"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
def test_media_with_a_trailing_index_opens_the_exact_selected_samples(tmp_path):
    media = tmp_path / "trailing.mp4"
    command = ["ffmpeg", "-v", "error", "-nostdin"]
    subprocess.run(command + ["-f", "lavfi", "-i", "sine=frequency=523:sample_rate=16000:duration=9",
                              "-c:a", "aac", str(media)], check=True)
    data = media.read_bytes()
    assert data.index(b"moov") > data.index(b"mdat")
    clip = call("media", data, segment=2, startMs=5160, endMs=6350, audioStream=0)
    reference = subprocess.check_output(command + ["-i", str(media), "-map", "0:0", "-ss", "5.16", "-t", "1.19",
                                                  "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"])
    with wave.open(BytesIO(b64decode(clip["data"]))) as decoded:
        assert decoded.readframes(decoded.getnframes()) == reference
    assert len(reference) == 1190 * 32


def test_media_input_is_a_private_descriptor_closed_even_on_failure(monkeypatch):
    saved = []
    def abort(args, **kwargs):
        source = kwargs["stdin"]
        assert source.seekable() and source.read() == b"media"
        assert args[args.index("-protocol_whitelist") + 1] == "fd"
        assert args[args.index("-i") + 1] == "fd:"
        saved.append(source)
        raise subprocess.TimeoutExpired(args, 5)

    monkeypatch.setattr(subprocess, "run", abort)
    with pytest.raises(subprocess.TimeoutExpired):
        citation.audio(b"media", dict(startMs=100, endMs=430, segment=1))
    assert saved[0].closed


def test_limit_cannot_promote_a_partial_hit(monkeypatch):
    words = "Order approved"
    data = paged(19, {1, 19}, words)
    request = dict(source=words, sent=words, claim=words, quotes=[], kind="pdf")
    monkeypatch.setattr(citation, "MAX_PDF_CHARACTERS", 30)
    assert citation.preview(request, data) == citation.fallback("limit")
    monkeypatch.setattr(citation, "MAX_INPUT_BYTES", 3)
    assert citation.audio(b"abcd", dict(startMs=0, endMs=800, segment=1)) == citation.fallback("limit")


@pytest.mark.parametrize("order", [False, True])
def test_each_quote_locates_only_its_passage(order):
    quotes = ["Тираж документа 27 листов", "Выпуск приложения 43 листа"]
    if order:
        quotes.reverse()
    claim = " и ".join(f"«{part}»" for part in quotes)
    original = docx(*quotes)
    for i, part in enumerate(quotes):
        result = call("docx", original, part, claim=claim, quotes=quotes)
        assert result["paragraph"] == i + 1 and result["text"] == part
        assert call("docx", original, part, sent="Введение", claim=claim, quotes=quotes)["reason"] == "no_witness"


def test_quantity_past_the_excerpt_survives_a_title_only_in_context():
    title, lower, upper = "Package sizes", "Copper batch 31 units", "Copper batch 42 units"
    body = "Введение " * 100 + "\n" + lower + "\n" + upper
    request = dict(claim=f'In "{title}", {upper}.', context=title, quotes=[title])
    original = docx(title, lower, upper)
    assert call("docx", original, body, **request)["paragraph"] == 3
    assert call("docx", original, title + "\n" + body, **request)["paragraph"] == 3
    assert call("docx", original, body, sent=body[:-len(upper)], **request)["reason"] == "no_witness"
    assert call("docx", original, title, **request)["reason"] == "no_witness"
    assert call("docx", docx(title), body, distinguishOriginal=True, **request)["reason"] == "no_original_match"


def test_name_or_units_alone_never_resolve_the_actor_or_product():
    actor = "Лилия Мороз"
    claim = f'В разделе «Торги» {actor} направила план'
    source = "Торги\nЛилия Мороз\nЛилия Снежная направила план"
    for quotes in [["Торги"], ["Торги", actor]]:
        assert call("docx", docx(*source.splitlines()), source, claim=claim, quotes=quotes,
                    role=True)["reason"] == "no_witness"
    action = actor + " направила план"
    assert call("docx", docx("Торги", action), "Торги\n" + action, claim=claim,
                quotes=["Торги"], role=True)["paragraph"] == 2
    assert call("docx", docx("Copper 35 units"), "Copper 35 units", claim="Bronze 35 units")["reason"] == "no_witness"


def test_retrieval_has_no_claim_and_offers_all_original_choices():
    parts = ["План датирован вторником", "План датирован четвергом"]
    source = "\n".join(parts)
    args = dict(inspect=True, claim="", quotes=[])
    assert [item["paragraph"] for item in call("docx", docx(*parts), source, **args)["choices"]] == [1, 2]
    assert call("docx", docx(*parts), source, choice=2, **args)["text"] == parts[1]
    assert call("docx", docx(*parts), source, sent=parts[0], **args)["text"] == parts[0]


def test_native_crop_includes_the_subject_and_distinguishing_value():
    from test_pdf_routes import fixture_pdf, text
    title, low, high = "Annual total", "Cobalt stock 45", "Cobalt stock 91"
    pdf = fixture_pdf([b"\n".join(text(line.encode(), y=y) for line, y in [(title, 145), (low, 105), (high, 55)])])
    answer = call("pdf", pdf, "\n".join([title, low, high]), claim='In "Annual total", Cobalt stock 91.',
                  quotes=[title])
    box = answer["bbox"]
    assert box["left"] <= 25 and box["right"] >= 101
    assert box["pageHeight"] - box["top"] < 80


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
@pytest.mark.parametrize("start,end", [(0, 270), (1450, 1880), (2880, 2999)])
def test_separate_audio_context_is_bounded_at_both_edges(start, end):
    data = BytesIO()
    pcm = bytes(range(256)) * 375
    with wave.open(data, "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(pcm)
    for expanded in [False, True]:
        out = call("media", data.getvalue(), startMs=start, endMs=end, audioStream=0, segment=2, context=expanded)
        a, b = (max(0, start - 1000), min(3000, end + 1000)) if expanded else (start, end)
        assert (out["startMs"], out["endMs"]) == (a, b)
        assert (out["transcriptStartMs"], out["transcriptEndMs"]) == (start, end)
        assert out["sampleCount"] == (b - a) * 16
        with wave.open(BytesIO(b64decode(out["data"])), "rb") as f:
            assert f.readframes(f.getnframes()) == pcm[a*32:b*32]
    assert call("media", data.getvalue(), startMs=5000, endMs=124000, audioStream=0,
                segment=1, context=True)["reason"] == "limit"


def test_plain_text_requires_the_local_predicate_and_a_complete_sent_value():
    a = "Жанна Ветер ведёт журнал."
    b = "Жанна Солнце рисует карты."
    c = "Стоимость печати 95 рублей."
    source = "\n".join([a, b, c])
    for claim in ["Жанна Ветер рисует карты.", "Жанна поручила оформить счёт.", "Стоимость печати 92 рубля."]:
        assert call("text", source.encode(), source, claim=claim, role="Жанна" in claim)["reason"] == "no_witness"
    assert call("text", source.encode(), source, claim=c, sent=a + "\n" + b)["reason"] == "no_witness"
    assert call("text", source.encode(), source, claim=c)["text"] == c
    assert call("text", source.encode(), source, claim=a, role=True)["text"] == a


def test_independent_quantities_inside_a_long_rendered_sentence():
    first = "Сигнал повторяют через 49 минут"
    second = "Ответ приходит через 75 минут"
    prefix = "Пауза " * 160
    source = prefix + first + "."
    claim = f"Отчёты «{first}» и «{second}»."
    request = dict(claim=claim, quotes=[first, second])
    assert call("text", source.encode(), source, **request)["kind"] == "text"
    assert call("text", source.encode(), source, sent=prefix, **request)["reason"] == "no_witness"
    assert call("docx", docx(source), source, **request)["paragraph"] == 1


@pytest.mark.parametrize("template,heading,evidence", [
    ('В главе «{}» говорится «{}».', 'План работ', 'Смета согласована'),
    ('«{1}» отмечено под заголовком «{0}».', 'Узел 8', 'Товар на складе 23 тонны'),
    ('Section "{}" states "{}".', 'Operations 300', 'Release approved'),
    ('"{1}" appears under the heading "{0}".', 'Logistics', 'Freight weight 26 kg'),
    ('Under “{}” the note says “{}”.', 'Factory 7', 'Shipment completed'),
    ('«{1}» в разделе «{0}».', 'Дальний маршрут 18', 'Продажа подтверждена'),
])
def test_locator_is_never_an_alternative_to_the_quoted_fact(template, heading, evidence):
    claim = template.format(heading, evidence)
    original = docx(heading, evidence)
    quotes = sorted((heading, evidence), key=claim.index)
    args = dict(claim=claim, quotes=quotes)
    body = heading + "\n" + evidence
    for supplied in [heading, body]:
        rejected = call("docx", original, supplied, sent=heading, **args)
        assert rejected == {"kind": "passage", "reason": "no_witness"}
    for supplied in [evidence, body]:
        assert call("docx", original, supplied, **args)["paragraph"] == 2


@pytest.mark.parametrize("reverse", [True, False])
def test_independent_action_and_quantity_remain_distinct(reverse):
    first, second = "The invoice was signed", "Final price 61 credits"
    quotes = [first, second]
    if reverse:
        quotes.reverse()
    claim = " and ".join(f'"{part}"' for part in quotes)
    original = docx(first, second)
    for n, part in enumerate([first, second], 1):
        assert call("docx", original, part, claim=claim, quotes=quotes)["paragraph"] == n
    both = call("docx", original, first + "\n" + second, claim=claim, quotes=quotes)
    assert [entry["paragraph"] for entry in both["choices"]] == [1, 2]


def test_statement_role_does_not_hide_a_complete_quoted_quantity_in_a_long_sentence():
    first = "Мотор останавливается через 14 секунд"
    second = "Система перезапускается через 19 минут"
    start = "Сводка " * 150
    body = start + first + "."
    args = dict(claim=f"Указаны «{first}» и «{second}».", role=True, quotes=[first, second])
    assert call("text", body.encode(), body, **args)["kind"] == "text"
    assert call("text", body.encode(), body, sent=start, **args)["reason"] == "no_witness"


@pytest.mark.parametrize("header,full,short", [
    ("Мост 41", "Срок продлили на месяц", "Срок продлили"),
    ("Delivery", "Customers accepted the order", "Customers accepted"),
])
def test_partial_fact_is_not_an_alternative_to_its_complete_quotation(header, full, short):
    claim = f'"{header}": "{full}"'
    note = header + "\n" + short
    result = call("docx", docx(header, short, full), note, claim=claim, quotes=[header, full])
    assert result == {"kind": "passage", "reason": "no_witness"}


@pytest.mark.parametrize("template,heading,fact", [
    ('«{}» тарауында «{}» делінген.', 'Алтын желі 48', 'Тапсырыс саны 64 дана'),
    ('«{1}» деп «{0}» кестесінде көрсетілген.', 'Айлық есеп 7', 'Билеттер сатылды'),
    ('«{}» деген атаудағы «{}» мәліметі.', 'Басты шығыс', 'Жоспар өзгерді'),
    ('«{}»-де «{}» көрсетілген.', 'Мәтін 56', 'Құбыр ұзындығы 11 метр'),
    ('«{}» есебінен «{}» деген жол табылды.', 'Күн 20', 'Аралық 27 шақырым'),
])
def test_a_postposed_source_never_witnesses_an_independent_fact(template, heading, fact):
    claim = template.format(heading, fact)
    quotes = sorted([heading, fact], key=claim.index)
    original = docx(fact, heading)
    body = heading + "\n" + fact
    req = dict(claim=claim, quotes=quotes)
    for source in [heading, body]:
        assert call("docx", original, source, sent=heading, **req) == {"kind": "passage", "reason": "no_witness"}
    for source in [fact, body]:
        target = call("docx", original, source, **req)
        assert target["paragraph"] == 1 and target["text"] == fact


@pytest.mark.parametrize("join", [" және ", " де, ", ", "])
def test_coordinated_claims_keep_both_distinct_subjects(join):
    parts = ["Түскен өтініш 19 дана", "Кеткен хат 71 дана"]
    claim = join.join("«" + part + "»" for part in parts)
    for i, source in enumerate(parts):
        assert call("docx", docx(*parts), source, claim=claim, quotes=parts)["paragraph"] == i+1
    result = call("docx", docx(*parts), "\n".join(parts), claim=claim, quotes=parts)
    assert [target["paragraph"] for target in result["choices"]] == [1, 2]


def test_numbered_name_without_a_proven_relation_cannot_stand_for_a_second_amount():
    name = "Кешен 27"
    fact = "Күріш қоры 80 қап"
    claim = f"«{name}» жайлы «{fact}»."
    req = dict(claim=claim, quotes=[name, fact])
    data = docx(name, fact)
    assert call("docx", data, name, **req) == {"kind": "passage", "reason": "no_witness"}
    assert call("docx", data, fact, **req)["paragraph"] == 2


@pytest.mark.parametrize("join", [" және ", " and ", " и ", ", "])
def test_coordinated_short_values_with_an_independent_quantity(join):
    parts = ["Revenue 62", "Total sales 65 units"]
    claim = join.join("«" + part + "»" for part in parts)
    for i, part in enumerate(parts):
        assert call("docx", docx(*parts), part, claim=claim, quotes=parts)["paragraph"] == i + 1


def test_a_short_measure_after_an_explicit_location_remains_the_only_fact():
    heading = "Сілтеме 840"
    quantity = "Жиыны 83"
    claim = f'«{heading}» кестесінде «{quantity}» көрсетілген.'
    original = docx(heading, quantity)
    result = call("docx", original, heading + "\n" + quantity, claim=claim, quotes=[heading, quantity])
    assert result["paragraph"] == 2
