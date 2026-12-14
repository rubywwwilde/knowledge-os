"""The language hint on the PDF route and in the shared page reading (SPEC-013, AC-8)."""

from hashlib import sha256
import logging
import re

import pytest

from memory_os.model_roles import ModelError, ModelRoles, Role
from memory_os.reader import read_host_pdf
from test_pdf_routes import IMAGE, fixture_pdf, text

SAMPLE = __import__("pathlib").Path(__file__).parent / "fixtures" / "trace_samples" / "pdf.txt"
ENVELOPE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}) \[IMP:(\d{1,2})\]\[([a-z_]{1,32})\]\[([A-Z_]{1,32})\] (.+?) *$")
# Fixed digests of the request text before the hint existed (reference copy of the source of T-022).
_PINS = __import__("json").loads((SAMPLE.parent.parent / "picture_pins.json").read_text())
SYSTEM_SHA, MIXED_SHA, SCAN_SHA = _PINS["system"], _PINS["mixed"], _PINS["scan"]
SENTENCE = (" Write descriptions, claims and summaries in Russian. "
            "Transcribe legible text exactly as written, in its own language.")
LETTERS = "абвгдежзийклмнопрстуфхцчшщъыьэюя"
RUSSIAN = ["это описание вымышленного архива который открывается каждый будний день",
           "читальный зал находится на втором этаже рядом с лестницей и окном во двор",
           "посетители оставляют вещи в шкафу и получают номерок у дежурного сотрудника",
           "каталог хранится в ящиках и обновляется каждую пятницу после закрытия зала",
           "по субботам проходят встречи читателей и небольшие выставки редких изданий"]


def russian_map():
    entries = "".join(f"<{0x80 + i:02X}> <{ord(c):04X}>\n" for i, c in enumerate(LETTERS))
    return ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
            "1 begincodespacerange <00> <FF> endcodespacerange\n"
            f"{len(LETTERS)} beginbfchar\n{entries}endbfchar\nendcmap end end\n").encode()


def russian_line(value):
    return bytes(0x80 + LETTERS.index(c) if c in LETTERS else ord(c) for c in value)


def mixed_page(lines, y=300):
    return b" ".join(text(line, y=y - 14 * n) for n, line in enumerate(lines)) + b" " + IMAGE


def stub(calls):
    def read(number, png, mode, **keywords):
        calls.append((number, mode, keywords))
        return f"Fictional visual {number}"
    return read


def run(tmp_path, pages, to_unicode=None):
    data = fixture_pdf(pages, to_unicode)
    path = tmp_path / "fiction.pdf"
    path.write_bytes(data)
    calls = []
    return read_host_pdf(str(path), sha256(data).hexdigest(), page_reader=stub(calls)), calls


def test_russian_native_text_gives_the_page_reader_the_code_ru_and_logs_it(tmp_path, caplog):
    with caplog.at_level(logging.DEBUG):
        result, calls = run(tmp_path, [mixed_page([russian_line(line) for line in RUSSIAN])], russian_map())
    assert result.reason is None and result.pages["mixed"] == 1
    assert calls == [(1, "mixed", {"language": "ru"})]
    started = [r.getMessage() for r in caplog.records if "[PAGE_MODEL_STARTED]" in r.getMessage()]
    assert len(started) == 1 and started[0].endswith("page=1 language=ru")


def test_english_gets_en_and_other_or_no_text_gets_no_hint(tmp_path, caplog):
    english = [b"The fictional archive opens at nine on every weekday and closes at five in the evening.",
               b"Readers leave their coats in the cupboard and take a numbered tag from the clerk on duty.",
               b"The catalogue is kept in drawers and is updated every Friday after the reading room closes.",
               b"On Saturdays the readers meet and a small display of rare editions is shown to the public."]
    with caplog.at_level(logging.DEBUG):
        _, calls = run(tmp_path, [mixed_page(english)])
        assert calls == [(1, "mixed", {"language": "en"})]
        _, calls = run(tmp_path, [mixed_page([b"Short note."])])
        assert calls == [(1, "mixed", {})]
        _, calls = run(tmp_path, [IMAGE])  # a scan with no native text at all
        assert calls == [(1, "scan", {})]
    started = [r.getMessage() for r in caplog.records if "[PAGE_MODEL_STARTED]" in r.getMessage()]
    assert [("language=" in line) for line in started] == [True, False, False]


def test_trace_keys_equal_the_shared_sample(tmp_path, caplog):
    line = SAMPLE.read_text(encoding="utf-8").splitlines()
    assert len(line) == 1
    match = ENVELOPE.fullmatch(line[0])
    assert match and (match[3], match[4]) == ("extract_text", "PAGE_MODEL_STARTED") and match[2] == "8"
    sample = re.findall(r"(\w+)=\S*", match[5])
    optional = {"language"}
    assert "language" in sample
    with caplog.at_level(logging.DEBUG):
        run(tmp_path, [mixed_page([russian_line(line) for line in RUSSIAN])], russian_map())
        run(tmp_path, [mixed_page([b"Short note."])])
    seen = [set(re.findall(r"(\w+)=\S*", m.group(5)))
            for m in (ENVELOPE.fullmatch("2026-01-01 00:00:00,000 " + r.getMessage()) for r in caplog.records)
            if m and m[4] == "PAGE_MODEL_STARTED"]
    assert len(seen) == 2
    assert seen[0] == set(sample) and seen[1] == set(sample) - optional


def prompts(monkeypatch, roles, unit="picture", **keywords):
    got = []
    monkeypatch.setattr(Role, "ask", lambda self, system, user, schema, timeout, **_: got.append((system, user[0]["text"]))
                        or {"text": "x", "claims": [], "credits": []})
    read = roles.page_reader("x", unit=unit)
    read(1, b"x", "mixed", **keywords)
    read(2, b"x", "scan", **keywords)
    return got


def test_without_a_hint_the_request_text_is_the_reference_text(monkeypatch):
    roles = ModelRoles(page_role=Role("fixture", "http://127.0.0.1", ""))
    got = prompts(monkeypatch, roles)
    assert sha256(got[0][0].encode()).hexdigest() == SYSTEM_SHA
    assert sha256(got[0][1].encode()).hexdigest() == MIXED_SHA
    assert sha256(got[1][1].encode()).hexdigest() == SCAN_SHA
    # SPEC-108, R1: a PDF page asks for no listed lines; the rest of its request is a picture's.
    listed = " List in lines every line of printed text in the image, each exactly as printed, in reading order; empty if none."
    page = prompts(monkeypatch, roles, unit="page")
    assert [text.replace(" Return lines empty.", listed) for _, text in page] == [text for _, text in got]


def test_a_code_appends_only_the_one_sentence_and_names_the_language(monkeypatch):
    roles = ModelRoles(page_role=Role("fixture", "http://127.0.0.1", ""))
    plain = prompts(monkeypatch, roles)
    for code, name in (("ru", "Russian"), ("kk", "Kazakh"), ("en", "English")):
        hinted = prompts(monkeypatch, roles, language=code)
        assert hinted[0][0] == plain[0][0]
        assert [h[1] for h in hinted] == [p[1] + SENTENCE.replace("Russian", name) for p in plain]


def test_an_unlisted_code_is_refused_before_any_request(monkeypatch):
    roles = ModelRoles(page_role=Role("fixture", "http://127.0.0.1", ""))
    monkeypatch.setattr(Role, "ask", lambda *a, **_: pytest.fail("a request was sent"))
    with pytest.raises(ModelError, match="invalid_language"):
        roles.page_reader("x")(1, b"x", "mixed", language="xx")


def test_the_instance_setting_is_a_default_when_the_source_gives_no_hint(monkeypatch):
    base = {"MEMORY_OS_PAGE_MODEL": "fixture", "MEMORY_OS_PAGE_ENDPOINT": "http://127.0.0.1"}
    with pytest.raises(ModelError, match="invalid_model_config"):
        ModelRoles.from_env({**base, "MEMORY_OS_VISUAL_LANGUAGE": "xx"})
    assert ModelRoles.from_env(base).visual_language is None
    roles = ModelRoles.from_env({**base, "MEMORY_OS_VISUAL_LANGUAGE": "kk"})
    assert prompts(monkeypatch, roles)[0][1].endswith("in Kazakh. Transcribe legible text exactly as written, in its own language.")
    assert prompts(monkeypatch, roles, language="en")[0][1].endswith("in English. Transcribe legible text exactly as written, in its own language.")
    assert roles.page_reader("x").default_language == "kk"
