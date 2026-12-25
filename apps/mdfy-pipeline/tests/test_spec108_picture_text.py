"""A picture reading keeps the lines the model listed and quoted, and says when text is still missing (SPEC-108; AC-1,
AC-2). The page model is a double that answers as DeepSeek V4.1 Flash did on the acceptance's invented three-line picture."""

import pytest

from memory_os import not_run
from memory_os.converters import pdf_text
from memory_os.model_roles import ModelRoles, Role
from memory_os.visual_evidence import MAX_PAGE_ANSWER, PAGE_SCHEMA, complete_text, validate_visual_shape
from memory_os.visual_input import NormalizedPicture, VisualReading, normalize_picture, open_visual_session, read_visual
from test_visual_input import data

LINES = ["Fictional tide gauge", "Dune dock code 46127", "File the signed dock record."]


def claim(quote):
    return {"subject": "s", "relation": "r", "object": "o", "attribution": "Observation of the page", "quote": quote}


def answer(text, quotes=(), lines=None, credits=()):
    reply = {"text": text, "claims": [claim(q) for q in quotes], "credits": list(credits)}
    if lines is not None:
        reply["lines"] = list(lines)
    return reply


def session_with(pictures, monkeypatch, *answers):
    roles = ModelRoles(page_role=Role("page", "http://127.0.0.1:1", ""))
    session = open_visual_session(roles, "a" * 64)
    script, seen = list(answers), []

    def read(ordinal, png, mode, **kwargs):
        seen.append(mode)
        return script.pop(0) if len(script) > 1 else script[0]

    monkeypatch.setattr(session, "_read", read)
    picture = normalize_picture(data(pictures, "still.png"), session=session)
    assert isinstance(picture, NormalizedPicture)
    return session, picture, seen


def run(session, picture, mode="scan", native=""):
    events = []
    with not_run.collecting() as ledger:
        reading = read_visual("picture", 1, picture, native, session,
                              lambda importance, block, **facts: events.append((block, facts)), mode=mode)
    return reading, events, dict(ledger)


# R · recovery --------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["scan", "mixed"])
def test_the_lines_only_the_quotes_hold_are_kept_in_the_reading(pictures, monkeypatch, mode):
    session, picture, _ = session_with(pictures, monkeypatch, answer(LINES[0], LINES))
    reading, events, ledger = run(session, picture, mode)
    assert isinstance(reading, VisualReading)
    assert reading.text == "\n".join(LINES)                     # each line once, in the answer's order
    assert len(reading.claims) == 3 and reading.dropped_claims == 0
    assert ("PAGE_TEXT_RECOVERED", {"picture": 1, "mode": mode, "lines": 2}) in events
    assert ledger == {}


def test_a_description_with_the_lines_in_its_claims_gets_the_lines(pictures, monkeypatch):
    described = "A rounded card holds three left-aligned lines of dark text and an orange square."
    session, picture, _ = session_with(pictures, monkeypatch, answer(described, LINES))
    reading, _, _ = run(session, picture, "mixed")
    assert reading.text == "\n".join([described, *LINES])


def test_a_quote_of_the_native_text_is_not_added(pictures, monkeypatch):
    session, picture, _ = session_with(pictures, monkeypatch, answer(LINES[0], [LINES[0], "the gauge log is signed"]))
    reading, events, _ = run(session, picture, "mixed", native="Text: the gauge log is signed at the end of each cycle.")
    assert reading.text == LINES[0] and not [e for e in events if e[0] == "PAGE_TEXT_RECOVERED"]


def test_a_reading_whose_quotes_are_in_its_text_is_unchanged(pictures, monkeypatch):
    text = "\n".join(LINES)
    session, picture, _ = session_with(pictures, monkeypatch, answer(text, ["Dune dock code", LINES[2]]))
    reading, events, _ = run(session, picture)
    assert reading.text == text and not [e for e in events if e[0] == "PAGE_TEXT_RECOVERED"]


def test_completion_adds_a_longer_quote_once_and_listed_lines_then_claims_then_credits():
    reply = answer("Fictional tide gauge", ["Dune dock", "Dune dock code 46127", "Dune dock"],
                   credits=[{"role": "title", "value": "Dock record", "quote": "Dock record"}])
    completed, added, cut = complete_text(reply)
    assert completed["text"] == "Fictional tide gauge\nDune dock code 46127\nDock record" and (added, cut) == (2, 0)
    listed = answer("A board.", ["Dune dock code 46127"], lines=LINES)
    completed, added, cut = complete_text(listed)
    assert completed["text"] == "A board.\n" + "\n".join(LINES) and (added, cut) == (3, 0)
    assert "lines" not in completed                                           # never stored with the evidence
    assert complete_text(answer("x", ["x"]))[0]["text"] == "x"
    # native text and the reading's own text are compared as the native-repeat check compares: case and spacing ignored
    assert complete_text(answer("x", ["The  Gauge\nlog"]), "the gauge log is signed") == (answer("x", ["The  Gauge\nlog"]), 0, 0)
    assert complete_text(answer("DUNE dock", [], lines=["Dune  dock", ""]))[1:] == (0, 0)


def test_the_pdf_page_route_keeps_the_quoted_lines(tmp_path):
    """A scanned PDF page read by the page model: the same recovery (R2)."""
    from memory_os.reader import read_host_pdf
    from test_pdf_routes import IMAGE, put

    source = put(tmp_path, [IMAGE])
    result = read_host_pdf(*source, page_reader=lambda number, png, mode: answer(LINES[0], LINES))
    assert result.visual_answers == {1: "\n".join(LINES)}
    assert len(result.visual_evidence[1]["claims"]) == 3


# D · a loss that remains is said --------------------------------------------------------------------------------------------

def test_the_listed_lines_complete_a_reading_whose_text_and_quotes_lack_them(pictures, monkeypatch):
    """Measured on Flash: `text` holds the first line only and no quote holds the others, but `lines` lists all three."""
    session, picture, _ = session_with(pictures, monkeypatch, answer(LINES[0], [], lines=LINES))
    reading, events, ledger = run(session, picture, "scan")
    assert reading.text == "\n".join(LINES) and not reading.incomplete and ledger == {}
    assert ("PAGE_TEXT_RECOVERED", {"picture": 1, "mode": "scan", "lines": 2}) in events


def test_lines_left_out_by_the_size_bound_are_said_in_the_ledger_and_the_log(pictures, monkeypatch):
    long = "x" * (MAX_PAGE_ANSWER - 30)
    session, picture, _ = session_with(pictures, monkeypatch, answer(long, [], lines=["Dune dock code 46127",
                                                                                      "File the signed dock record."]))
    monkeypatch.setattr("memory_os.visual_input.MAX_ADDITIONS", 10 * MAX_PAGE_ANSWER)
    reading, events, ledger = run(session, picture, "scan")
    assert reading.incomplete and reading.text == long + "\nDune dock code 46127"
    assert ("PAGE_TEXT_INCOMPLETE", {"picture": 1, "mode": "scan", "lines": 1}) in events
    assert ledger == {"text_incomplete": 1}


def test_the_same_picture_placed_again_is_counted_again(pictures, monkeypatch):
    long = "x" * (MAX_PAGE_ANSWER - 30)
    session, picture, _ = session_with(pictures, monkeypatch, answer(long, [], lines=["Dune dock code 46127",
                                                                                      "File the signed dock record."]))
    monkeypatch.setattr("memory_os.visual_input.MAX_ADDITIONS", 10 * MAX_PAGE_ANSWER)
    run(session, picture, "scan")
    with not_run.collecting() as ledger:
        again = session.reuse(data(pictures, "still.png"), picture.unit, "scan", 2, language=None)
    assert again is not None and again.incomplete and dict(ledger) == {"text_incomplete": 1}


def test_an_answer_without_lines_is_completed_from_its_quotes_only(pictures, monkeypatch):
    session, picture, _ = session_with(pictures, monkeypatch, answer(LINES[0]))
    reading, events, ledger = run(session, picture, "scan")
    assert reading.text == LINES[0] and ledger == {} and not reading.incomplete


def test_the_schema_asks_for_the_lines_and_an_answer_without_them_stays_valid():
    assert "lines" in PAGE_SCHEMA["required"] and PAGE_SCHEMA["properties"]["lines"]["type"] == "array"
    validate_visual_shape(answer("x"))
    validate_visual_shape(answer("x", lines=[]))
    validate_visual_shape(answer("x", lines=LINES))
    # Any list of strings is accepted: `lines` only helps, so a line break, a tab or a long list never refuses a reading.
    validate_visual_shape(answer("x", lines=["a\nb", "c\td", "x" * 2000] + ["y"] * 300))
    for bad in (3, "a line", [3], None):
        with pytest.raises(ValueError):
            validate_visual_shape({**answer("x"), "lines": bad})


def test_the_prompt_asks_a_picture_for_its_lines_and_a_page_for_none(monkeypatch):
    sent = []
    monkeypatch.setattr(Role, "ask", lambda self, system, user, schema, timeout, **kw: sent.append(user[0]["text"]) or answer("x", lines=[]))
    roles = ModelRoles(page_role=Role("fixture", "http://127.0.0.1", ""))
    read = roles.page_reader("a" * 64, unit="picture")
    read(1, b"png", "scan")
    read(1, b"png", "mixed")
    roles.page_reader("a" * 64)(1, b"png", "scan")
    asked = " List in lines every line of printed text in the image, each exactly as printed, in reading order; empty if none."
    assert asked in sent[0] and asked in sent[1] and asked not in sent[2] and " Return lines empty." in sent[2]


# Review findings of 2026-12-14 ------------------------------------------------------------------------------------------------

def test_listed_items_are_split_cleaned_and_bounded_and_what_cannot_be_added_is_counted():
    many = [f"row {number}" for number in range(205)]
    completed, added, left_out = complete_text(answer("x", [], lines=["Dune dock\ncode 46127", "File\tthe record", *many]))
    assert completed["text"].split("\n")[:4] == ["x", "Dune dock", "code 46127", "File the record"]
    assert added == 200 and left_out == 8                 # 3 + 205 listed lines: 200 kept, 8 distinct past MAX_LINES and missing
    completed, added, left_out = complete_text(answer("x", [], lines=["bell \x07 line", "kept line"]))
    assert completed["text"] == "x\nkept line" and (added, left_out) == (1, 1)


def test_the_text_comes_before_a_claim_whose_quote_a_line_repeats():
    reply = answer("Code 46127", ["46127"], lines=["Dune dock code 46127"])
    completed, added, left_out = complete_text(reply)
    assert completed["text"] == "Code 46127\nDune dock code 46127" and (added, left_out) == (1, 0)


def test_a_quote_across_two_printed_lines_is_whole_or_completed_line_by_line():
    assert complete_text(answer("Dune dock\ncode 46127", ["Dune dock\ncode 46127"]))[1:] == (0, 0)
    completed, added, left_out = complete_text(answer("A board.", ["Dune dock\ncode 46127"]))
    assert completed["text"] == "A board.\nDune dock\ncode 46127" and (added, left_out) == (2, 0)


def test_a_line_past_the_first_200_counts_as_lost_only_when_the_text_lacks_it():
    rows = [f"row {number} of the ledger" for number in range(250)]
    assert complete_text(answer("\n".join(rows), [], lines=rows))[1:] == (0, 0)
    assert complete_text(answer("\n".join(rows[:240]), [], lines=rows))[1:] == (0, 10)


def test_typographic_variants_are_not_added_twice_and_short_lines_are_whole_words():
    assert complete_text(answer("Code A\u20117 \u201cdock\u201d", [], lines=["Code A-7 \"dock\""]))[1:] == (0, 0)
    assert complete_text(answer("Code a-7", [], lines=["CODE A\u20137"]))[1:] == (0, 0)
    completed, added, _ = complete_text(answer("Station 12 of the gauge", [], lines=["2"]), "Table A appears here")
    assert completed["text"].endswith("\n2") and added == 1             # "2" is not in "12", nor in the native text
    assert complete_text(answer("x", [], lines=["Code A-7", "code a-7"]))[1] == 1


def test_a_quote_holding_a_native_paragraph_is_left_out_and_counted():
    native = "Figure 1. The dock board shows the calibration codes of the gauge for each tide cycle."
    quote = "The dock board shows the calibration codes of the gauge for each tide cycle. Code 46127"
    completed, added, left_out = complete_text(answer("A board.", [quote]), "Caption.\n\n" + native.split(". ", 1)[1])
    assert completed["text"] == "A board." and (added, left_out) == (0, 1)


def test_a_longer_line_takes_the_place_of_the_shorter_one_it_holds():
    completed, _, _ = complete_text(answer("x", ["Dune dock", "File the record", "Dune dock code 46127"]))
    assert completed["text"] == "x\nDune dock code 46127\nFile the record"


def test_a_refused_reading_logs_no_recovery_and_counts_nothing(pictures, monkeypatch):
    native = " ".join(["Tide gauge handover. The crew calibrates the gauge before each tide cycle on the dock."] * 4)
    reply = answer(native, [], lines=LINES)
    session, picture, _ = session_with(pictures, monkeypatch, reply)
    reading, events, ledger = run(session, picture, "mixed", native=native)
    assert getattr(reading, "reason", None) == "native_text_repeated"
    assert not [e for e in events if e[0] in ("PAGE_TEXT_RECOVERED", "PAGE_TEXT_INCOMPLETE")] and ledger == {}


def test_the_pdf_route_says_a_line_left_out_only_for_an_accepted_page(tmp_path, monkeypatch):
    from memory_os.converters import pdf_text as route
    from memory_os.reader import read_host_pdf
    from test_pdf_routes import IMAGE, put

    long = "x" * (route.MAX_PAGE_ANSWER - 30)
    source = put(tmp_path, [IMAGE])
    with not_run.collecting() as ledger:
        result = read_host_pdf(*source, page_reader=lambda number, png, mode: answer(
            long, ["Dune dock code 46127", "File the signed dock record."], lines=["ignored on a page"]))
    assert result.visual_answers == {1: long + "\nDune dock code 46127"}
    assert dict(ledger) == {"text_incomplete": 1}
    monkeypatch.setattr(route, "MAX_ADDITIONS", 10)          # the page is refused: nothing is said or counted
    with not_run.collecting() as ledger:
        (tmp_path / "b").mkdir()
        read_host_pdf(*put(tmp_path / "b", [IMAGE]), page_reader=lambda number, png, mode: answer(
            long, ["Dune dock code 46127", "File the signed dock record."]))
    assert "text_incomplete" not in dict(ledger)


def test_a_later_describe_sees_the_completed_transcription(monkeypatch):
    sent = []

    def ask(self, system, user, schema, timeout, **kw):
        sent.append(user)
        if schema is PAGE_SCHEMA:
            return answer(LINES[0], [], lines=LINES)
        raise model_roles.ModelError("stop")

    from memory_os import model_roles
    monkeypatch.setattr(Role, "ask", ask)
    read = ModelRoles(page_role=Role("fixture", "http://127.0.0.1", "")).page_reader("a" * 64, unit="picture")
    read(1, b"png", "scan")
    with pytest.raises(model_roles.ModelError):
        read(1, b"png", "describe")
    assert sent[1][-1]["text"] == "\n".join(LINES)


def test_a_short_line_is_present_only_as_a_whole_line():
    reply = answer("Station 12 of the gauge\nStation 2", [], lines=["Fictional", "2", "Code: 7Q-42", "3", "Station 2"])
    completed, added, _ = complete_text(reply, "Table 3 here\n3")
    assert completed["text"].split("\n")[2:] == ["Fictional", "2", "Code: 7Q-42"] and added == 3
    assert complete_text(answer("x", [], lines=["y" * 40_000]))[1:] == (0, 1)


def test_two_listed_lines_merge_only_when_they_are_the_same_line():
    completed, added, left_out = complete_text(answer("x", [], lines=["Fictional", "2", "3", "Table 2"]))
    assert completed["text"].split("\n")[1:] == ["Fictional", "2", "3", "Table 2"] and (added, left_out) == (4, 0)
    completed, added, _ = complete_text(answer("x", [], lines=["A B C", "A B C", "a  b c", "A B C D"]))
    assert completed["text"].split("\n")[1:] == ["A B C", "A B C D"] and added == 2
    completed, added, _ = complete_text(answer("x", ["Table 2"], lines=["2"]))
    assert completed["text"].split("\n")[1:] == ["2", "Table 2"] and added == 2      # "2" is not inside a quote's line


def test_a_model_repeating_itself_is_compared_a_bounded_number_of_times(monkeypatch):
    from memory_os import visual_evidence
    calls = []
    real = visual_evidence._holds
    monkeypatch.setattr(visual_evidence, "_holds", lambda folded, part: calls.append(1) or real(folded, part))
    rows = [f"row {number} of the ledger" for number in range(200)]
    looping = rows + ["Dune dock code 46127"] * 20_000 + [f"tail {number} of the loop" for number in range(3_000)]
    completed, added, left_out = complete_text(answer("x", [], lines=looping))
    assert added == 200 and left_out == 1 + 3_000          # the repeated line once, then each distinct tail line
    assert len(calls) < 200 * 205 + 2 * visual_evidence.MAX_TAIL_CHECKED


def test_a_repeated_line_past_the_first_200_is_not_counted_lost():
    rows = [f"row {number} of the ledger" for number in range(200)]
    assert complete_text(answer("x", [], lines=rows + [rows[5]] * 500))[1:] == (200, 0)
    assert complete_text(answer("x", [], lines=["same line"] * 60_000))[1:] == (1, 0)
    long = [f"{number} " + "y" * 40_000 for number in range(3)]
    assert complete_text(answer("x", [], lines=rows + long))[1:] == (200, 3)


# A model that writes `lines` apart from `text` puts white space where the page breaks -------------------------------------------

from memory_os.visual_evidence import validate_visual_answer


def spaced(text, lines, quotes=(), **kwargs):
    completed, added, left_out = complete_text(answer(text, quotes, lines=lines), **kwargs)
    return completed["text"].split("\n"), added, left_out


def test_one_space_between_the_listed_lines_is_a_line_break():
    assert spaced("Қойма журналы Кілт сөреде тұр.", ["Қойма журналы", "Кілт сөреде тұр."]) == (
        ["Қойма журналы", "Кілт сөреде тұр."], 0, 0)


def test_two_or_more_spaces_are_one_break_and_leave_no_space_at_the_ends():
    assert spaced("Harbour log  Ferry leaves at nine.   Rope is stored.",
                  ["Harbour log", "Ferry leaves at nine.", "Rope is stored."]) == (
        ["Harbour log", "Ferry leaves at nine.", "Rope is stored."], 0, 0)


def test_nothing_between_the_lines_is_the_step_of_before():
    lines = ["Harbour log", "Ferry leaves at nine."]
    joined = "Harbour logFerry leaves at nine."
    assert complete_text(answer(joined, [], lines=lines))[0]["text"].split("\n") == lines


def test_a_quote_across_a_cut_keeps_that_cut_and_the_claim():
    text = "Журнал причала Паром уходит в девять. Канат лежит в сарае."
    lines = ["Журнал причала", "Паром уходит", "в девять.", "Канат лежит в сарае."]
    quote = "Паром уходит в девять."
    reply = answer(text, [quote], lines=lines)
    completed, added, left_out = complete_text(reply)
    assert completed["text"].split("\n") == ["Журнал причала", quote, "Канат лежит в сарае."] and (added, left_out) == (0, 0)
    assert validate_visual_answer(completed)["claims"][0]["quote"] == quote


def test_short_cells_are_present_and_two_quotes_keep_their_cells_together():
    assert spaced("Rope 5 Lamp 12", ["Rope", "5", "Lamp", "12"]) == (["Rope", "5", "Lamp", "12"], 0, 0)
    reply = answer("Rope 5 Lamp 12", ["Rope 5", "Lamp 12"], lines=["Rope", "5", "Lamp", "12"])
    completed, added, left_out = complete_text(reply)
    assert completed["text"].split("\n") == ["Rope 5", "Lamp 12"] and (added, left_out) == (0, 0)
    assert len(validate_visual_answer(completed)["claims"]) == 2


def test_a_doubtful_cut_with_nothing_in_it_costs_that_cut_and_not_the_page():
    text = "Қойма журналы Договор 1250 тенге"
    completed, added, _ = complete_text(answer(text, [], lines=["Қойма журналы", "Договор 1", "250 тенге"]))
    assert completed["text"].split("\n") == ["Қойма журналы", "Договор 1250 тенге", "Договор 1", "250 тенге"] and added == 2
    assert "1250" in completed["text"]
    # nothing between any of the lines: the whole text, then the lines, as before
    completed, added, _ = complete_text(answer("Акт 12 3", [], lines=["Акт 1", "2 3"]))
    assert completed["text"].split("\n") == ["Акт 12 3", "Акт 1", "2 3"] and added == 2


def test_a_repeat_printed_on_the_page_stays_a_repeat():
    lines = ["Есік жабық.", "Терезе ашық.", "Есік жабық."]
    assert spaced("Есік жабық. Терезе ашық. Есік жабық.", lines) == (lines, 0, 0)


def test_lines_that_are_not_the_text_change_nothing_in_the_text():
    for lines in (["Журнал", "Паром уходит в девять."], ["Паром уходит в девять.", "Журнал"]):
        completed, added, _ = complete_text(answer("Журналы Паром уходит в девять.", [], lines=lines))
        assert completed["text"].split("\n")[0] == "Журналы Паром уходит в девять."
        assert added == len(completed["text"].split("\n")) - 1


def test_a_text_at_the_limit_is_restored_with_spaces_and_left_alone_with_nothing_between():
    first, second = "a" * 40, "b" * 40
    text = first + " " + second
    completed, _, _ = complete_text(answer(text, [], lines=[first, second]), limit=len(text))
    assert completed["text"] == first + "\n" + second
    joined = first + second
    completed, added, left_out = complete_text(answer(joined, [], lines=[first, second]), limit=len(joined))
    assert completed["text"] == joined and (added, left_out) == (0, 2)


def test_outside_the_rule_the_text_is_as_it_was():
    lines = ["Harbour log", "Ferry leaves at nine."]
    own = "Harbour log Ferry\nleaves at nine."
    assert complete_text(answer(own, [], lines=lines))[0]["text"].startswith(own)
    assert complete_text(answer("Harbour log Ferry leaves at nine.", []))[0]["text"] == "Harbour log Ferry leaves at nine."
    assert complete_text(answer("Harbour log Ferry leaves at nine.", [], lines=lines), "Dock office notes")[0]["text"] == (
        "Harbour log Ferry leaves at nine.")
    assert complete_text(answer("Harbour log Ferry leaves at nine.", [], lines=lines), scan=False)[0]["text"] == (
        "Harbour log Ferry leaves at nine.")
    assert complete_text(answer("12 34", [], lines=["12", "34"]))[0]["text"].split("\n")[0] == "12 34"
    assert complete_text(answer("Only one line here", [], lines=["Only one line here"]))[0]["text"] == "Only one line here"


def test_only_white_space_changes_where_the_rule_applies():
    text = "Қойма журналы  Кілт сөреде тұр. Мөр басылған.\tАқ қағаз"
    lines = ["Қойма журналы", "Кілт сөреде тұр.", "Мөр басылған.", "Ақ қағаз"]
    completed = complete_text(answer(text, [], lines=lines))[0]["text"]
    assert completed.split() == text.split() and completed.split("\n") == lines
