"""Decode the original fragments from a separate worker, with no providers."""

from base64 import b64decode
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave
from zipfile import ZipFile

import pytest
from PIL import Image, ImageDraw

from memory_os import citation


def call(kind, data, words="", **kwargs):
    """Run the worker as the server does: the request alone on standard input, the original on descriptor 3 (read-only)."""
    request = {"kind": kind, "source": words, "sent": words, "claim": words, "quotes": [], **kwargs}
    with tempfile.NamedTemporaryFile() as original:
        original.write(data)
        original.flush()
        proc = subprocess.run(["sh", "-c", 'exec "$0" -IB "$1" 3<"$2"', sys.executable, str(Path(citation.__file__)), original.name],
                              input=json.dumps(request).encode() + b"\n",
                              stdout=subprocess.PIPE, check=True, timeout=30)
    return json.loads(proc.stdout)


def docx(*paragraphs):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        body = "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in paragraphs)
        archive.writestr("word/document.xml",
                         '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         f'<w:body>{body}</w:body></w:document>')
    return data.getvalue()



def pdf_lines(*lines, pages=1):
    """A native-text PDF whose first page holds each line at its own height."""
    from test_pdf_routes import fixture_pdf, text
    content = b"\n".join(text(line.encode(), y=140 - 40 * i) for i, line in enumerate(lines))
    return fixture_pdf([content] + [text(b"Standing order")] * (pages - 1))


def test_a_one_line_passage_opens_its_own_paragraph_whatever_the_claim_says():
    # The claim is another language and shares no word with the line; the passage alone decides.
    line = "Перенести на 21 мая"
    for index in [0, 2]:
        paragraphs = ["Начало", "Обсуждение", "Конец"]
        paragraphs.insert(index, line)
        for claim in [line, "Move it to the 21st of May", "21 мамырға ауыстыру"]:
            target = call("docx", docx(*paragraphs), line, claim=claim)
            assert target["paragraph"] == index + 1 and target["text"] == line
            assert (target["precision"], target["lineChoice"], target["contentLines"]) == ("line", "single", 1)


def test_a_repeated_paragraph_is_a_choice_and_a_choice_opens_one_of_them():
    text = "Перенести на 21 мая"
    original = docx(text, "Пауза", text)
    answer = call("docx", original, text)
    assert answer["reason"] == "ambiguous" and [c["paragraph"] for c in answer["choices"]] == [1, 3]
    assert "text" not in answer
    assert call("docx", original, text, choice=2)["before"] == "Пауза"
    assert call("docx", original, text, choice=3)["reason"] == "invalid_choice"


@pytest.mark.parametrize("claim,expected", [
    ("Maria checks the water supplies by 15 February.", "passage"),   # another script shares only the number: one token is not enough
    ("Мария проверяет запасы воды до 15.02.", "line"),
    ("Сроки работ уточняются.", "passage"),                           # no shared token
])
def test_the_claim_only_picks_among_the_passages_own_lines(claim, expected):
    lines = ["Мария проверяет запасы воды до 15 февраля.", "Склад закрыт на ремонт со вторника.", "Раздел согласован."]
    target = call("docx", docx("Заголовок", *lines, "После"), "\n".join(lines), claim=claim)
    assert target["precision"] == expected and target["contentLines"] == 3
    if expected == "line":
        assert target["paragraph"] == 2 and target["lineChoice"] == "unique"
    else:
        # the union of the passage's own paragraphs, never a neighbour
        assert (target["paragraph"], target["last"]) == (2, 4) and target["lineChoice"] == "no_overlap"


def test_a_date_shared_with_another_script_is_not_evidence_for_the_line_that_holds_it():
    lines = ["Дата: 4 февраля 2025 г.", "Дастан предложил заменить лифт до июня.", "Раздел согласован."]
    claim = "Dastan proposed swapping the lift by June on 4 February 2025."
    target = call("docx", docx("Протокол", *lines, "После"), "\n".join(lines), claim=claim)
    assert target["precision"] == "passage" and target["lineChoice"] == "no_overlap"
    same = call("docx", docx("Протокол", *lines, "После"), "\n".join(lines), claim="Дастан предложил заменить лифт 4 февраля 2025.")
    assert same["precision"] == "line" and same["paragraph"] == 3


def test_a_line_that_shares_words_is_chosen_when_a_header_shares_only_the_date():
    lines = ["Дата: 4 12 15 20 2025", "Дастан предложил заменить лифт осенью.", "Раздел согласован."]
    claim = "Дастан предложил 4 12 15 20 2025."
    target = call("docx", docx("Протокол", *lines, "После"), "\n".join(lines), claim=claim)
    assert target["precision"] == "line" and target["paragraph"] == 3 and target["lineChoice"] == "unique"


def test_two_lines_that_fit_the_claim_equally_open_the_whole_passage():
    lines = ["Склад закрыт со вторника.", "Склад закрыт с четверга."]
    target = call("docx", docx(*lines), "\n".join(lines), claim="Склад закрыт")
    assert target["precision"] == "passage" and target["lineChoice"] == "tie"
    assert (target["paragraph"], target["last"]) == (1, 2)


def test_a_short_line_is_never_picked_by_overlap():
    lines = ["Итого", "Склад закрыт на ремонт со вторника до пятницы."]
    target = call("docx", docx(*lines), "\n".join(lines), claim="Итого склад закрыт на ремонт со вторника")
    assert target["lineChoice"] == "unique" and target["paragraph"] == 2
    short = ["Лазурит 15", "Склад закрыт."]   # a short line with a digit is content
    assert call("docx", docx(*short), "\n".join(short), claim="Лазурит 15 февраля")["paragraph"] == 1
    tiny = ["Итого", "Склад закрыт на ремонт."]
    target = call("docx", docx(*tiny), "\n".join(tiny), claim="Итого итого итого")
    assert target["precision"] == "passage" and target["lineChoice"] in {"no_overlap", "short_line"}


def test_headings_picture_labels_and_a_second_reading_are_not_content_lines():
    source = ("## Раздел\n![Фото](a.png)\nUncertain alignment (OCR reading)\nVisual transcription\n"
              "Проверка теплицы назначена на 17 января.")
    assert [t for _, _, t in citation.content_lines(source)] == ["Проверка теплицы назначена на 17 января."]


def test_only_a_scans_second_reading_drops_a_sentence_that_wraps_an_earlier_one():
    first = "Проверка теплицы назначена на 17 января."
    scan = f"{first}\n\nUncertain alignment (scan reading)\n\nЖУРНАЛ  Осмотр  {first}"
    assert [t for _, _, t in citation.content_lines(scan)] == [first]
    # the same two lines in an ordinary file are both content, and so is a line before the label
    plain = f"{first}\nЖУРНАЛ  Осмотр  {first}"
    assert len(citation.content_lines(plain)) == 2
    before = f"Uncertain alignment (scan reading)\n{first}\n\nЖУРНАЛ  Осмотр  {first}"
    assert len(citation.content_lines(before)) == 2                    # all after the label: nothing earlier to repeat
    assert len(citation.content_lines(f"ЖУРНАЛ  Осмотр  {first}\nUncertain alignment (scan reading)\n{first}")) == 2


def test_a_longer_content_line_is_never_dropped_in_an_ordinary_file_and_a_partial_word_is_not_a_second_reading():
    for first, second in (("До переноса встречи Марат готовит отчёт к пятнице.", "Марат готовит отчёт к пятнице."),
                          ("Please confirm.", "confirm."), ("Please reconfirm.", "confirm.")):
        source = first + "\n" + second
        assert [t for _, _, t in citation.content_lines(source)] == [first, second]
    scan = "Uncertain alignment (scan reading)\nPlease reconfirm.\nconfirm."
    assert len(citation.content_lines(scan)) == 2                       # a partial word wraps nothing


def test_the_token_rule_has_no_language_tables():
    tokens = citation.claim_tokens("Проверка 15.02 до 15 февраля, пятнадцатого")
    assert "#15" in tokens and "#2" in tokens and "прове" in tokens
    # a month or a number word is a word like any other: no folding to a number
    assert "#m2" not in tokens and "#15" in tokens and "пятна" in tokens
    source = open(citation.__file__, encoding="utf-8").read()
    for word in ["январ", "феврал", "january", "один", "восемь"]:
        assert word not in source.casefold()


def test_native_pdf_opens_the_chosen_line_or_the_union_of_the_passage():
    lines = ["Cobalt stock reorder", "Annual total", "Cobalt stock 91 units"]
    pdf = pdf_lines(*lines)
    one = call("pdf", pdf, "\n".join(lines), claim="Cobalt stock 91")
    assert (one["precision"], one["lineChoice"]) == ("line", "unique") and one["number"] == 1
    whole = call("pdf", pdf, "\n".join(lines), claim="Nothing in common here")
    assert (whole["precision"], whole["lineChoice"]) == ("passage", "no_overlap")
    assert whole["bbox"]["bottom"] - whole["bbox"]["top"] > one["bbox"]["bottom"] - one["bbox"]["top"]
    assert whole["bbox"]["top"] <= one["bbox"]["top"] and whole["bbox"]["bottom"] >= one["bbox"]["bottom"]
    assert "data" in one and "data" in whole


def test_a_conversion_location_wins_over_the_text_layer_and_a_scan_without_one_opens_its_page():
    data = BytesIO()
    pages = [Image.new("RGB", (180, 240), "white") for _ in range(2)]
    ImageDraw.Draw(pages[1]).rectangle((35, 55, 68, 90), fill="navy")
    pages[0].save(data, "PDF", save_all=True, append_images=pages[1:], resolution=72)
    line = "Сумма 67 тысяч"
    extent = {"offset": 180, "bytes": len(line.encode())}
    box = {"origin": "top_left", "unit": "pt", "pageWidth": 180, "pageHeight": 240, "left": 26, "right": 80, "top": 44, "bottom": 100}
    place = {"kind": "page", "number": 2, "bbox": box, "sourceRange": extent}
    target = call("pdf", data.getvalue(), line, sourceRange=extent, locations=[place], page={"first": 2, "last": 2})
    assert target["number"] == 2 and target["bbox"] == box and target["precision"] == "line"
    # no geometry, one page holds the passage: the page opens and the Web says the place is not marked
    page = call("pdf", data.getvalue(), line, page={"first": 2, "last": 2})
    assert page["number"] == 2 and page["precision"] == "page" and "data" in page
    # no geometry and no unique page: the pages are the choices
    many = call("pdf", data.getvalue(), line, page={"first": 1, "last": 2})
    assert many["reason"] == "ambiguous" and [c["number"] for c in many["choices"]] == [1, 2]
    assert call("pdf", data.getvalue(), line, page={"first": 1, "last": 2}, choice=2)["number"] == 2


def test_the_same_facts_in_each_language_take_the_same_route():
    sets = {"ru": ["Мария проверяет запасы воды до 15 февраля.", "Склад закрыт на ремонт.", "Раздел согласован."],
            "kk": ["Мария суды 15 ақпанға дейін тексереді.", "Қойма жөндеуге жабық.", "Бөлім келісілді."],
            "en": ["Maria checks the water supplies by 15 February.", "The warehouse is closed for repairs.", "The section is agreed."]}
    claims = {"ru": "Мария проверяет запасы воды до 15 февраля", "kk": "Мария суды 15 ақпанға дейін тексереді",
              "en": "Maria checks the water supplies by 15 February"}
    routes = {}
    for code, lines in sets.items():
        target = call("docx", docx(*lines), "\n".join(lines), claim=claims[code])
        routes[code] = (target["precision"], target["lineChoice"], target["paragraph"])
    assert routes["ru"] == routes["kk"] == routes["en"] == ("line", "unique", 1)


def paged(count, hits, claim):
    from test_pdf_routes import fixture_pdf, text
    return fixture_pdf([text(claim.encode() if n in hits else b"Standing order")
                        for n in range(1, count + 1)])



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




def test_a_picture_opens_the_frame_that_holds_the_passages_line_and_a_choice_picks_one():
    data = BytesIO()
    Image.new("RGB", (14, 23), "red").save(data, "TIFF", save_all=True, append_images=[Image.new("RGB", (14, 23), "blue")])
    text = "Октябрь 2031"
    frames = [{"number": n, "text": text} for n in [1, 2]]
    assert call("image", data.getvalue(), text, frames=[frames[1]])["number"] == 2
    assert call("image", data.getvalue(), text, frames=frames)["reason"] == "ambiguous"
    assert call("image", data.getvalue(), text, frames=frames, choice=2)["number"] == 2


def test_a_location_outside_the_original_is_invalid_and_a_bad_choice_is_refused():
    pdf = pdf_lines("Cobalt stock reorder")
    assert call("pdf", pdf, "Cobalt stock reorder", page={"first": 1, "last": 9})["reason"] == "invalid_location"
    assert call("pdf", pdf, "Cobalt stock reorder", page={"first": 0, "last": 1})["reason"] == "invalid_location"
    picture = BytesIO()
    Image.new("RGB", (14, 23), "red").save(picture, "PNG")
    assert call("image", picture.getvalue(), "Октябрь 2031", frames=[{"number": 5, "text": "Октябрь 2031"}])["reason"] == "invalid_location"
    original = docx("Перенести на 21 мая", "Пауза", "Перенести на 21 мая")
    for choice in (0, 3):
        assert call("docx", original, "Перенести на 21 мая", choice=choice)["reason"] == "invalid_choice"


def test_a_passage_with_too_many_lines_or_too_many_places_is_refused_with_limit():
    many_lines = "\n".join(f"Строка номер {n} о работе." for n in range(300))
    assert call("docx", docx(*many_lines.split("\n")), many_lines)["reason"] == "limit"
    line = "Перенести на 21 мая"
    assert call("docx", docx(*[line] * 40), line)["reason"] == "limit"
    assert call("docx", docx(*[line] * 40), line, choice=2)["reason"] == "limit"


def test_an_inspection_without_a_claim_marks_the_whole_passage_and_never_guesses_a_line():
    first, second = "Перенести на 21 мая", "Согласовать бюджет до пятницы"
    original = docx("Начало", first, second, "Конец")
    whole = call("docx", original, first + "\n" + second, claim="")
    assert (whole["paragraph"], whole["last"], whole["precision"], whole["lineChoice"]) == (2, 3, "passage", "no_overlap")
    assert whole["text"] == first + "\n" + second
    # a line that is written twice in the original is still the passage's own choice, offered as choices
    twice = call("docx", docx(first, "Пауза", first, second), first + "\n" + second, claim="")
    assert twice["reason"] == "ambiguous" and [c["paragraph"] for c in twice["choices"]] == [1, 3]
    pdf = pdf_lines("Cobalt stock reorder", "Annual total")
    marked = call("pdf", pdf, "Cobalt stock reorder\nAnnual total", claim="")
    assert (marked["precision"], marked["lineChoice"]) == ("passage", "no_overlap") and marked["number"] == 1


def test_a_pdf_or_picture_over_its_limits_is_refused_with_limit():
    pages = pdf_lines("Standing order", pages=40)
    assert call("pdf", pages, "Перенести на 21 мая", page={"first": 1, "last": 40})["reason"] == "limit"     # more pages than choices
    big = BytesIO()
    Image.new("1", (8001, 8001), 1).save(big, "PNG")
    assert call("image", big.getvalue(), "Октябрь 2031")["reason"] == "limit"


def test_a_scan_uses_only_the_locations_inside_the_passages_own_range():
    data = BytesIO()
    pages = [Image.new("RGB", (180, 240), "white") for _ in range(2)]
    ImageDraw.Draw(pages[1]).rectangle((65, 45, 100, 75), fill="navy")
    pages[0].save(data, "PDF", save_all=True, append_images=pages[1:], resolution=72)
    line = "Сумма 67 тысяч"
    extent = {"offset": 180, "bytes": len(line.encode())}

    def place(number, offset, left):
        return {"kind": "page", "number": number, "sourceRange": {"offset": offset, "bytes": len(line.encode())},
                "bbox": {"origin": "top_left", "unit": "pt", "pageWidth": 180, "pageHeight": 240, "left": left, "right": left + 50,
                         "top": 40, "bottom": 80}}
    elsewhere, own = place(1, 900, 10), place(2, 180, 60)
    target = call("pdf", data.getvalue(), line, sourceRange=extent, locations=[elsewhere, own], page={"first": 1, "last": 2})
    assert target["number"] == 2 and target["bbox"]["left"] == 60 and target["precision"] == "line"
    # a location whose range is not the passage's source (wrong length) never counts: the pages are offered instead
    liar = call("pdf", data.getvalue(), line, sourceRange={**extent, "bytes": 3}, locations=[own], page={"first": 1, "last": 2})
    assert liar["reason"] == "ambiguous" and [c["number"] for c in liar["choices"]] == [1, 2]


def test_too_many_places_for_one_line_never_turn_into_a_partial_hit():
    first, repeated = "Согласовать бюджет до пятницы", "Перенести на 21 мая"
    original = docx(first, *[repeated] * 40)
    got = call("docx", original, first + "\n" + repeated, claim="")
    assert got["reason"] == "limit" and "paragraph" not in got


# -- SPEC-328: an original over 10 MB opens; its pixels, pages and bytes of the part decide the memory, not its size -----------

def test_a_pdf_a_picture_and_a_word_file_over_ten_megabytes_open_their_place():
    pdf = pdf_lines("Standing order moved to 21 May", pages=1)
    head, rest = pdf.split(b"\n", 1)
    big_pdf = head + b"\n" + b"%" + b"padding " * 1_400_000 + b"\n" + rest          # a comment before the first object: about 11 MB
    assert len(big_pdf) > 11_000_000
    page = call("pdf", big_pdf, "Standing order moved to 21 May", claim="Standing order moved to 21 May")
    assert page["kind"] == "page" and page["number"] == 1 and b64decode(page["data"])[:4] == b"\x89PNG"

    noise = BytesIO()
    Image.new("RGB", (3200, 3200), (10, 200, 30)).save(noise, "BMP")
    assert len(noise.getvalue()) > 10_000_000
    picture = call("image", noise.getvalue(), "Октябрь 2031")
    assert picture["kind"] == "frame" and picture["number"] == 1

    word = BytesIO()
    with ZipFile(word, "w") as archive:
        archive.writestr("word/document.xml",
                         '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                         "<w:p><w:r><w:t>First paragraph</w:t></w:r></w:p><w:p><w:r><w:t>Second paragraph</w:t></w:r></w:p></w:body></w:document>")
        archive.writestr("word/media/padding.bin", bytes(11_000_000))          # a part the worker never reads
    assert len(word.getvalue()) > 10_000
    opened = call("docx", word.getvalue(), "Second paragraph", claim="Second paragraph")
    assert opened["kind"] == "paragraph" and opened["paragraph"] == 2 and opened["text"] == "Second paragraph"


# ---- a Word file's numbers, notes and cells (SPEC-337 part 4) ----

W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
CLAUSES = ('<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl>'
           '<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1.%2."/></w:lvl></w:abstractNum>'
           '<w:num w:numId="1"><w:abstractNumId w:val="1"/></w:num>')


def numbered(body, numbering=CLAUSES, footnotes=""):
    """A Word file whose paragraphs are numbered by the file's own list, with foot notes if given."""
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("word/document.xml", f'<w:document {W_NS}><w:body>{body}</w:body></w:document>')
        if numbering:
            archive.writestr("word/numbering.xml", f"<w:numbering {W_NS}>{numbering}</w:numbering>")
        if footnotes:
            archive.writestr("word/footnotes.xml", f"<w:footnotes {W_NS}>{footnotes}</w:footnotes>")
    return data.getvalue()


def item(text, level=0, number=1):
    return f'<w:p><w:pPr><w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="{number}"/></w:numPr></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>'


def plain(text):
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


CONTRACT = numbered(item("Subject of the agreement") + item("The seller delivers steel", 1) + item("The buyer pays the price", 1) + plain("Payment is final")
                    + item("Liability"))


@pytest.mark.parametrize("line, number", [("- 1.2. The buyer pays the price", 3), ("- The buyer pays the price", 3)])
def test_a_line_of_a_word_note_opens_its_paragraph_with_its_number_and_a_note_without_numbers_opens_too(line, number):
    target = call("docx", CONTRACT, line, claim=line)
    assert target["kind"] == "paragraph" and target["paragraph"] == number
    assert target["text"] == "1.2. The buyer pays the price"


def test_the_number_tells_two_equal_lines_apart_and_a_heading_of_the_note_is_a_paragraph():
    twice = numbered(item("Terms") + item("Terms") + item("Subject"))
    assert call("docx", twice, "- 2. Terms", claim="- 2. Terms")["paragraph"] == 2
    assert call("docx", twice, "# 3. Subject", claim="# 3. Subject")["paragraph"] == 3


def test_a_heading_with_an_old_false_number_does_not_stop_the_other_lines_of_the_passage_from_opening_their_place():
    assert call("docx", CONTRACT, "# 7. Liability\n- Payment is final", claim="")["paragraph"] == 4
    assert call("docx", CONTRACT, "# 7. Liability", claim="")["reason"] == "no_location"      # alone, it has no place to open


def test_a_cell_of_two_paragraphs_opens_each_and_a_table_tag_is_no_word():
    two = numbered(plain("Alpha clause") + plain("Beta clause"), numbering="")
    source = "<table><tr><td>Alpha clause<br>Beta clause</td></tr></table>"
    target = call("docx", two, source, claim="")
    assert (target["kind"], target["paragraph"], target.get("last")) == ("paragraph", 1, 2)


def test_a_foot_note_opens_from_its_mark_and_text_after_the_text_of_the_document():
    note = '<w:footnote w:id="2"><w:p><w:r><w:footnoteRef/></w:r><w:r><w:t>The price includes carriage</w:t></w:r></w:p></w:footnote>'
    data = numbered(plain("Price") + '<w:p><w:r><w:t>Terms</w:t></w:r><w:r><w:footnoteReference w:id="2"/></w:r></w:p>', numbering="", footnotes=note)
    target = call("docx", data, "[^1] The price includes carriage", claim="")
    assert target["kind"] == "paragraph" and target["paragraph"] == 3 and target["text"] == "[^1] The price includes carriage"


def test_a_note_cut_at_a_raised_digit_by_an_earlier_build_still_opens_its_paragraph():
    data = numbered('<w:p><w:r><w:t>Sales 10</w:t></w:r><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>6</w:t></w:r><w:r><w:t> units sold</w:t></w:r></w:p>', numbering="")
    assert call("docx", data, "- Sales 10", claim="")["paragraph"] == 1


def test_a_damaged_numbering_part_costs_the_numbers_and_not_the_place():
    data = numbered(item("Alpha clause") + item("Beta clause"), numbering="<w:abstractNum/><w:num w:numId=\"1\"/>")
    assert call("docx", data, "- Beta clause", claim="")["paragraph"] == 2


def test_a_word_file_that_declares_a_document_type_is_invalid_and_not_a_crash():
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("word/document.xml", f'<!DOCTYPE x><w:document {W_NS}><w:body/></w:document>')
    assert call("docx", data.getvalue(), "- Anything at all", claim="")["reason"] == "invalid_location"
