"""SPEC-023: the one decoding function of the text and CSV routes: every row, clause, veto and setting."""

import pytest

from memory_os.converters import text_decoding
from memory_os.converters.text_decoding import (
    NOT_TEXT, UNSUPPORTED, DecodeRefusal, Decoded, SettingInvalid, decode_text, legacy_mode,
)

NEW = text_decoding.SETTING
OLD = text_decoding.ALIAS
RU = "Привет, мир. Это короткий текст о порте и о лодках на воде."
UK = "Це український текст: їжак, єнот, ґанок і все."


def refused(data, environ=None):
    with pytest.raises(DecodeRefusal) as caught:
        decode_text(data, environ or {})
    return caught.value


def read(data, environ=None):
    return decode_text(data, environ or {})


# -- rows 1 to 5: what the bytes say themselves ---------------------------------------------


@pytest.mark.parametrize("mark", [b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"])
def test_row_1_a_utf32_mark_is_refused(mark):
    error = refused(mark + "text".encode("utf-32-le"))
    assert (error.args[0], error.check, error.weighed) == (UNSUPPORTED, "utf32", None)


@pytest.mark.parametrize(("data", "encoding"), [
    (b"\xff\xfe" + RU.encode("utf-16-le"), "utf-16-le"),
    (b"\xfe\xff" + RU.encode("utf-16-be"), "utf-16-be"),
    (b"\xff\xfe" + "😀 emoji".encode("utf-16-le"), "utf-16-le"),
])
def test_row_2_a_utf16_mark_is_decoded(data, encoding):
    decoded = read(data)
    assert decoded.encoding == encoding and decoded.basis == "byte_order_mark" and decoded.weighed is None
    assert decoded.text == data[2:].decode(encoding)


@pytest.mark.parametrize("data", [
    b"\xff\xfe" + RU.encode("utf-16-le") + b"x",  # an odd byte count
    b"\xff\xfe" + b"a\x00\x00\xd8b\x00",  # a lone surrogate
    b"\xfe\xff" + b"\xd8\x00\x00a",
])
def test_row_2_a_broken_utf16_is_refused(data):
    error = refused(data)
    assert (error.args[0], error.check) == (UNSUPPORTED, "bom_invalid")


@pytest.mark.parametrize("data", [b"a\x00b", RU.encode("utf-16-le"), b"\xef\xbb\xbfa\x00", b"\x00"])
def test_row_3_a_nul_without_a_utf16_mark_is_not_text(data):
    error = refused(data)
    assert (error.args[0], error.check) == (NOT_TEXT, "nul")


def test_row_4_a_utf8_mark_is_removed_and_a_bad_body_after_it_is_refused():
    decoded = read(b"\xef\xbb\xbf" + RU.encode())
    assert (decoded.encoding, decoded.basis, decoded.text) == ("utf-8-bom", "byte_order_mark", RU)
    error = refused(b"\xef\xbb\xbfab\xff")
    assert (error.args[0], error.check) == (UNSUPPORTED, "bom_invalid")


def test_row_5_valid_utf8_is_read_and_never_reads_the_setting():
    for environ in ({}, {NEW: "koi8"}, {OLD: "koi8"}, {NEW: "none"}, {NEW: "auto", OLD: "none"}):
        decoded = read(RU.encode(), environ)
        assert decoded == Decoded(RU, "utf-8", "valid_utf8", None)
    assert read(b"").text == "" and read(b"plain ascii").basis == "valid_utf8"


# -- row 6 and 7: the setting ----------------------------------------------------------------


@pytest.mark.parametrize(("environ", "mode"), [
    ({}, "auto"), ({NEW: "auto"}, "auto"), ({NEW: "windows-1251"}, "windows-1251"),
    ({NEW: "windows-1252"}, "windows-1252"), ({NEW: "none"}, "none"),
    ({OLD: "windows-1251"}, "windows-1251"), ({OLD: "none"}, "none"),
    ({NEW: "none", OLD: "none"}, "none"), ({NEW: "windows-1251", OLD: "windows-1251"}, "windows-1251"),
])
def test_the_setting_chooses_the_mode_and_the_old_csv_name_is_an_alias(environ, mode):
    assert legacy_mode(environ) == mode


@pytest.mark.parametrize("environ", [
    {NEW: "koi8"}, {NEW: ""}, {NEW: "AUTO"}, {NEW: "utf-8"}, {OLD: "auto"}, {OLD: "windows-1252"}, {OLD: ""},
    {NEW: "auto", OLD: "none"}, {NEW: "windows-1252", OLD: "windows-1251"}, {NEW: "none", OLD: "windows-1251"},
    {NEW: "windows-1251", OLD: "koi8"},
])
def test_an_invalid_setting_or_two_names_that_disagree_raise(environ):
    with pytest.raises(SettingInvalid):
        legacy_mode(environ)
    with pytest.raises(SettingInvalid):
        decode_text(b"caf\xe9", environ)


def test_a_bad_setting_fails_only_a_file_that_reaches_the_fallback():
    bad = {NEW: "koi8"}
    for fine in (RU.encode(), b"\xef\xbb\xbfx", b"\xff\xfe" + b"a\x00"):
        assert decode_text(fine, bad).text
    with pytest.raises(SettingInvalid):
        decode_text(b"caf\xe9", bad)


def test_row_6_none_refuses_a_file_that_is_not_utf8():
    error = refused(RU.encode("cp1251"), {NEW: "none"})
    assert (error.args[0], error.check, error.weighed) == (UNSUPPORTED, "legacy_off", None)


def test_row_7_a_single_codec_is_read_without_weighing():
    ru = RU.encode("cp1251")
    one = read(ru, {NEW: "windows-1251"})
    assert (one.text, one.encoding, one.basis, one.weighed) == (RU, "windows-1251", "setting", None)
    two = read(ru, {NEW: "windows-1252"})
    assert (two.text, two.encoding, two.basis) == (ru.decode("cp1252"), "windows-1252", "setting")
    assert read(b"caf\xe9", {OLD: "windows-1251"}).text == "cafй"  # the CSV name keeps its SPEC-019 meaning


@pytest.mark.parametrize(("data", "environ"), [
    (b"x\x98", {NEW: "windows-1251"}), (b"x\x98", {OLD: "windows-1251"}),
    (b"x\x81", {NEW: "windows-1252"}), (b"x\x8d", {NEW: "windows-1252"}), (b"x\x8f", {NEW: "windows-1252"}),
    (b"x\x90", {NEW: "windows-1252"}), (b"x\x9d", {NEW: "windows-1252"}),
])
def test_row_7_an_undefined_byte_is_refused(data, environ):
    error = refused(data, environ)
    assert (error.args[0], error.check) == (UNSUPPORTED, "undefined_byte")


# -- row 8: the choice between the two Windows readings ---------------------------------------


def test_clause_1_readings_that_are_the_same_text_are_windows_1251_identical():
    for data in (b"Copyright \xa9 2026", b"\x93quoted\x94 \x96 and\x85", b"5\xb0 \xab x \xbb", b"\x99"):
        decoded = read(data)
        assert (decoded.encoding, decoded.basis, decoded.weighed) == ("windows-1251", "identical", None)
        assert decoded.text == data.decode("cp1252")


def test_a_russian_text_is_windows_1251_and_a_french_text_is_windows_1252():
    ru = read(RU.encode("cp1251"))
    assert (ru.encoding, ru.basis, ru.text) == ("windows-1251", "letters", RU)
    assert (ru.weighed.odd_1251, ru.weighed.veto_1251) == (0, "none")
    assert 20 * ru.weighed.odd_1252 > ru.weighed.words_1252  # the 1252 reading of Cyrillic is mostly odd
    fr = "Le café est très bon. Voilà, à bientôt, élève."
    decoded = read(fr.encode("cp1252"))
    assert (decoded.encoding, decoded.basis, decoded.text) == ("windows-1252", "letters", fr)
    assert decoded.weighed.odd_1252 == 0 and 20 * decoded.weighed.odd_1251 > decoded.weighed.words_1251


@pytest.mark.parametrize(("text", "odd"), [
    ("café", 0), ("Straße", 0), ("Zoë Émile José", 0), ("€ £ ½ × m²", 0), ("naïve façade", 0)])
def test_western_texts_never_turn_into_cyrillic(text, odd):
    decoded = read(text.encode("cp1252"))
    assert decoded.encoding == "windows-1252" and decoded.text == text
    assert decoded.weighed.odd_1252 == odd


def test_clause_a_a_word_of_cyrillic_and_latin_letters_is_odd():
    # 1251 reading `cafй`; the 1252 reading `café` is the plausible one
    weighed = read(b"caf\xe9 and more").weighed
    assert (weighed.words_1251, weighed.odd_1251, weighed.words_1252, weighed.odd_1252) == (1, 1, 1, 0)
    assert read(b"caf\xe9 and more").encoding == "windows-1252"


def test_clause_b_a_word_of_two_or_more_non_ascii_latin_letters_is_odd():
    weighed = read("Привет".encode("cp1251")).weighed  # the 1252 reading is `Ïðèâåò`
    assert (weighed.words_1252, weighed.odd_1252) == (1, 1)
    one = read(b"x \xe9").weighed  # a single `é` is not (b) and is not Cyrillic in the other reading
    assert one.odd_1252 == 0


def test_clause_c_a_single_letter_that_the_other_reading_does_not_make_a_letter_is_odd():
    # 1252 `ˆ` (88) is a letter whose 1251 counterpart `€` is none: odd in 1252, so 1251 is read
    low = read(b"a \x88 b")
    assert (low.weighed.odd_1252, low.weighed.odd_1251) == (1, 0) and low.encoding == "windows-1251"
    # 1251 `Ё` (A8) against 1252 `¨`: odd in 1251, so 1252 is read
    high = read(b"a \xa8 b")
    assert (high.weighed.odd_1251, high.encoding) == (1, "windows-1252")
    # `і` (B3) and `І` (B2) are spared, and the other reading's `³` is a word of one non-letter: both are plausible
    for byte in (b"\xb3", b"\xb2"):
        spared = read(b"x " + byte)
        assert spared.weighed.odd_1251 == 0 and spared.basis == "guessed"
    # with no other reading to compare (1251 has no `98`), a single letter is not odd
    alone = read(b"a \x98 \xe9")
    assert (alone.encoding, alone.weighed.words_1251, alone.weighed.words_1252, alone.weighed.odd_1252) == \
        ("windows-1252", None, 1, 0)


def test_clause_d_a_capital_after_a_small_letter_marks_words_of_four_letters_or_more():
    three = read("кВт".encode("cp1251")).weighed  # a unit name stays plausible
    assert (three.words_1251, three.odd_1251) == (1, 0)
    four = refused("кВтч".encode("cp1251")).weighed
    assert (four.words_1251, four.odd_1251) == (1, 1)
    assert read("15 кВт, 380 В; мощность 5 кВт".encode("cp1251")).basis == "letters"


@pytest.mark.parametrize(("good", "outcome"), [(18, "refused"), (19, "windows-1251")])
def test_plausible_means_at_most_one_odd_word_in_twenty(good, outcome):
    # `good` Russian words and one odd `cafй`, with the 1252 reading out of the way (garbled)
    data = " ".join(["да"] * good).encode("cp1251") + b" caf\xe9"
    if outcome == "refused":
        error = refused(data)
        assert (error.weighed.words_1251, error.weighed.odd_1251) == (good + 1, 1)
        assert error.check == "encoding_unknown"
    else:
        decoded = read(data)
        assert (decoded.encoding, decoded.weighed.words_1251, decoded.weighed.odd_1251) == (outcome, 20, 1)  # twenty marked words, one of them odd


def test_a_reading_with_no_marked_word_is_plausible_only_when_the_other_decodes():
    only = refused(b"a b \x98")  # 1251 is out; 1252 has `˜` and no word: not evidence either
    assert (only.weighed.words_1251, only.weighed.words_1252, only.weighed.odd_1252) == (None, 0, 0)
    both_empty = read(b"a b \xb9")  # 1251 `№`, 1252 `¹`: a word of one non-ASCII character in 1252
    assert both_empty.encoding in ("windows-1251", "windows-1252")


def test_both_plausible_is_windows_1251_guessed_and_the_text_may_be_wrong():
    for raw, text in ((b"Rendez-vous \xe0 5h", "Rendez-vous а 5h"), (b"Questo \xe8 vero", "Questo и vero"),
                      (b"Bad \xff", "Bad я"), (b"Ele \xe9 bom", "Ele й bom")):
        decoded = read(raw)
        assert (decoded.encoding, decoded.basis, decoded.text) == ("windows-1251", "guessed", text)
        assert decoded.weighed.odd_1251 == 0 and decoded.weighed.odd_1252 == 0
    assert read("я".encode("cp1251")).basis == "guessed" and read("и в с".encode("cp1251")).basis == "guessed"
    assert read(b"Volume is 10\xb3 litres").text == "Volume is 10і litres"


@pytest.mark.parametrize("letter", "ЂЃЌЋЏђѓќћџЉЊљњЈјЅѕ")
def test_the_south_slavic_veto(letter):
    data = (RU + letter).encode("cp1251") if letter.encode("cp1251")[0] != 0x98 else None
    error = refused(data)
    assert error.check == "encoding_unknown" and error.weighed.veto_1251 == "south_slavic"


def test_the_ukrainian_mix_veto_needs_both_kinds_of_letter():
    mixed = (RU + " ґ").encode("cp1251")
    error = refused(mixed)
    assert error.weighed.veto_1251 == "ukrainian_mix"
    plain = read(UK.encode("cp1251"))  # Ukrainian prose holds є ї ґ and none of ы э ъ ё
    assert (plain.encoding, plain.basis, plain.weighed.veto_1251) == ("windows-1251", "letters", "none")
    assert read((RU + " ы").encode("cp1251")).weighed.veto_1251 == "none"  # no letter only Ukrainian uses


def test_south_slavic_is_reported_when_both_vetoes_hold():
    error = refused((RU + " Ђ ґ ы").encode("cp1251"))
    assert error.weighed.veto_1251 == "south_slavic"


def test_a_vetoed_reading_is_not_plausible_however_few_odd_words_it_has():
    error = refused(("да " * 100 + "Ђ").encode("cp1251"))
    assert 20 * error.weighed.odd_1251 <= error.weighed.words_1251 and error.weighed.veto_1251 == "south_slavic"


def test_other_code_pages_are_refused_where_the_rule_sees_them():
    for codec in ("koi8_r", "cp866", "mac_cyrillic"):
        text = ("Привет, мир. Это длинный русский текст о порте, лодках и тумане над водой. " * 3).replace("—", "-")
        error = refused(text.encode(codec))
        assert error.check == "encoding_unknown" and error.args[0] == UNSUPPORTED
    kk = "Қазақстан Республикасының астанасы — Астана қаласы. Біз мұнда тұрамыз. " * 3
    assert refused(kk.encode("kz1048")).weighed.veto_1251 == "south_slavic"
    assert refused("Zażółć gęślą jaźń, być może. ".encode("cp1250") * 3).check == "encoding_unknown"


def test_the_choice_is_a_function_of_the_bytes_only():
    data = RU.encode("cp1251") * 50
    assert read(data) == read(bytes(bytearray(data)))


def test_every_byte_value_round_trips_through_each_codec_that_decodes_it():
    for codec, encoding in (("cp1251", "windows-1251"), ("cp1252", "windows-1252")):
        defined = 0
        for value in range(256):
            try:
                text = bytes([value]).decode(codec)
            except UnicodeDecodeError:
                continue
            defined += 1
            assert text.encode(codec) == bytes([value])
        assert defined == (255 if codec == "cp1251" else 251)
    for value in range(0x80, 0x100):  # never undefined in both
        one, two = (bytes([value]).decode(c, errors="replace") for c in ("cp1251", "cp1252"))
        assert not (one == "�" and two == "�")


def test_row_9_a_text_that_does_not_encode_back_is_refused(monkeypatch):
    lossy = Decoded("caf?", "windows-1252", "letters", None)
    monkeypatch.setattr(text_decoding, "_windows_auto", lambda data: lossy)
    error = refused(b"caf\xe9")
    assert (error.args[0], error.check) == (UNSUPPORTED, "round_trip")


def test_the_decision_on_fifty_mebibytes_is_bounded():
    """Measured in a child process: the peak of the test process is a high-water mark of everything that ran before
    (SPEC-099 fix round, M4: the run that failed here had been pushed to 2 GiB by an earlier test, which is fixed at its
    source; the child stays because the measurement is of this decision alone)."""
    import subprocess
    import sys
    from pathlib import Path

    script = (
        "import resource, sys\n"
        "from time import monotonic\n"
        "from memory_os.converters import text_decoding\n"
        "data = ('Это обычный русский текст для замера времени, строка номер раз. ' * 1000).encode('cp1251')\n"
        "data = data * (50 * 1024 * 1024 // len(data))\n"
        "start = monotonic()\n"
        "decoded = text_decoding.decode_text(data, {})\n"
        "assert decoded.encoding == 'windows-1251' and decoded.basis == 'letters'\n"
        "assert monotonic() - start < 60\n"
        "print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == 'darwin' else 1024))\n")
    src = Path(__file__).resolve().parents[1] / "src"
    done = subprocess.run([sys.executable, "-I", "-B", "-c", f"import sys; sys.path.insert(0, {str(src)!r})\n" + script],
                          capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-1500:]
    assert int(done.stdout.split()[-1]) < 1.5 * 1024**3


# -- the optimized weighing equals the rule as the specification words it ------------------------------------


def reference_weigh(text, other):
    """SPEC-023 step 2, written plainly: words, marked words, clauses (a) to (d); no memo, no chunks."""
    import re
    import unicodedata

    def latin(c):
        return "a" <= c <= "z" or "A" <= c <= "Z" or (c.isalpha() and unicodedata.name(c, "").startswith("LATIN"))

    marked = odd = 0
    for found in re.finditer(r"[^\W\d_]+", text):
        word = found.group()
        if all(ord(c) < 0x80 for c in word):
            continue
        marked += 1
        a = any("Ѐ" <= c <= "ӿ" for c in word) and any(latin(c) for c in word)
        b = len(word) >= 2 and all(ord(c) >= 0x80 and latin(c) for c in word)
        c_ = (len(word) == 1 and word not in "іІ" and other is not None and not other[found.start()].isalpha())
        d = len(word) >= 4 and any(x.isupper() and any(y.islower() for y in word[:i]) for i, x in enumerate(word))
        odd += bool(a or b or c_ or d)
    return marked, odd


def test_the_optimized_weighing_equals_the_plain_rule_on_texts_and_on_random_bytes():
    import random

    import text_encoding_fixtures as fixtures

    samples = [item.data for item in fixtures.small()] + [b"a \xa8 b", b"\x80\xa3\xb3 \xe9 caf\xe9 \xff"]
    rng = random.Random(23)
    samples += [bytes(rng.choice(b" \n,.abcdeXYZ\xc0\xe0\xe9\xf7\xd7\xa8\xb3\xb2\x80\x88\xcf\xef\xff") for _ in range(400))
                for _ in range(60)]
    chunked = text_decoding._CHUNK
    for data in samples:
        one, two = (data.decode(c, errors="strict") if _decodes(data, c) else None for c in ("cp1251", "cp1252"))
        for text, other in ((one, two), (two, one)):
            if text is not None:
                assert text_decoding._weigh(text, other) == reference_weigh(text, other)
    text_decoding._CHUNK = 7  # many chunk cuts: the counts must not change
    try:
        for data in samples[:20]:
            if _decodes(data, "cp1251") and _decodes(data, "cp1252"):
                one, two = data.decode("cp1251"), data.decode("cp1252")
                assert text_decoding._weigh(one, two) == reference_weigh(one, two)
    finally:
        text_decoding._CHUNK = chunked


def _decodes(data, codec):
    try:
        data.decode(codec)
        return True
    except UnicodeDecodeError:
        return False
