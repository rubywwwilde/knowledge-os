"""SPEC-069 amendment 39, AC-33: a quote that is the note's text without its markdown marks is found by a third try, its range holds the
marks, and the checks downstream read the quote's plain view. With SPEC-070's `as_written` check at entry (R5-S1) and amendment 38 (c)'s
neighbour scan on the plain view (R5-N3). Invented text only."""

import datetime as dt
import json

import pytest

from kos_graph import log
from kos_graph.extraction import mergeguard, model as model_mod, quotes, run as run_mod
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.note import EligibleText, Segment

from extraction_support import StubReader, answer, date, link, make_note, obj, params, value


def eligible(*texts):
    segments, offset, byte = [], 0, 0
    for t in texts:
        segments.append(Segment(offset, byte, t))
        offset += len(t)
        byte += len(t.encode()) + 7           # runs are apart in the note: something lies between them
    return EligibleText("".join(texts), segments, "x")


def find(text, quote):
    return quotes.find(eligible(text), [], quote)


def span(text, lo, hi):
    return text.encode()[lo:hi].decode()


# ---- (i) to (vi): found by marks, with the exact bytes, marks included

@pytest.mark.parametrize("text,quote,held", [
    ("Сегодня **12 ноября** курс начался.", "Сегодня 12 ноября курс начался.", "Сегодня **12 ноября** курс начался."),
    ("Это *курс* для всех.", "Это курс для всех.", "Это *курс* для всех."),
    ("Вот __итог__ недели.", "Вот итог недели.", "Вот __итог__ недели."),
    ("Вот _итог_ недели.", "Вот итог недели.", "Вот _итог_ недели."),
    ("Это ~~старое~~ решение.", "Это старое решение.", "Это ~~старое~~ решение."),
    ("Запусти `kos-graph` сейчас.", "Запусти kos-graph сейчас.", "Запусти `kos-graph` сейчас."),
    ("**Даурен:** Хочу наконец закрыть поток.", "Даурен: Хочу наконец", "**Даурен:** Хочу наконец"),
])
def test_i_ii_inline_marks_are_held_by_the_range(text, quote, held):
    r = find(text, quote)
    assert (r.found, r.match, r.text) == (True, "marks", held)
    assert span(text, *r.byte_range) == held


@pytest.mark.parametrize("hashes", ["#", "###"])
def test_iii_a_heading(hashes):
    text = hashes + " Итоги **недели**"
    r = find(text, "Итоги недели")
    assert (r.match, r.text, r.byte_range) == ("marks", text, (0, len(text.encode())))
    # the bare word is found by the exact try first, with its range at the word, as before (build note: AC-33 (iii)-(v))
    assert (find(hashes + " Итоги", "Итоги").match, find(hashes + " Итоги", "Итоги").text) == ("exact", "Итоги")


@pytest.mark.parametrize("indent", ["", "  "])
@pytest.mark.parametrize("marker", ["- ", "* ", "+ ", "1. ", "12) ", "- [x] "])
def test_iv_a_list_marker_starts_the_range(marker, indent):
    text = indent + marker + "**Ербол** агент"
    r = find(text, "Ербол агент")
    assert (r.found, r.match) == (True, "marks")
    assert r.byte_range[0] == len(indent) and r.text == marker + "**Ербол** агент"      # at the marker, never at the indent
    bare = find(indent + marker + "Ербол", "Ербол")
    assert (bare.match, bare.text) == ("exact", "Ербол")                                  # a bare item stays exact


def test_v_a_table_row_and_its_one_spaces():
    row = "| Ербол Касымов | агент |"
    assert len(row.encode()) == 42
    r = find(row, "Ербол Касымов агент")
    assert (r.match, r.byte_range, r.text) == ("marks", (0, 42), row)
    r = find("  " + row, "Ербол Касымов агент")
    assert (r.match, r.byte_range) == ("marks", (2, 44))
    r = find("| **Ербол** К. | агент |", "Ербол К.")
    assert (r.match, r.text) == ("marks", "| **Ербол** К. |")       # the space before the cell pipe belongs to the mark
    assert len("| Ербол".encode()) == 12


def test_v_the_quote_ербол_of_a_plain_row_is_found_exactly_and_by_marks_would_hold_the_pipe():
    r = find("| Ербол Касымов | агент |", "Ербол")
    assert (r.match, r.byte_range, r.text) == ("exact", (2, 12), "Ербол")      # at the word: `| ` is 2 bytes, `Ербол` 10
    kinds, pieces = quotes._view("| Ербол Касымов | агент |")
    text, index, _cells = pieces[0]
    at = text.find("Ербол")
    lo, hi = quotes._widen("| Ербол Касымов | агент |", kinds, index[at], index[at + 4] + 1)
    assert len("| Ербол Касымов | агент |"[:hi].encode()) - len("| Ербол Касымов | агент |"[:lo].encode()) == 12 and lo == 0


def test_vi_a_numbered_bold_line_is_held_whole():
    text = "1. **12 ноября** — занятие 1: вводное"
    r = find(text, "12 ноября — занятие 1: вводное")
    assert (r.match, r.text, r.byte_range) == ("marks", text, (0, len(text.encode())))


# ---- (vii) to (x-c): not found

@pytest.mark.parametrize("text,quote", [
    ("Согласовать с Эмре тему до 20 ноября.", "Согласовать тему лекции с Эмре до 20 ноября."),   # (vii) composed
    ("foo_bar", "foobar"),                                                                      # (viii) a word's `_` stays
    ("Смотри [гид](https://example.invalid/g).", "Смотри гид."),                                # (viii) a link is not decoded
    ("a\\*b", "ab"),                                                                            # (viii) an escaped mark stays
    ("a *b* c", "**"),                                                                          # (ix) marks only
    ("- Ербол\n- Касымов Арман", "Ербол Касымов"),                                              # (x-a)
    ("1. Ербол\n2. Касымов Арман", "Ербол Касымов"),                                            # (x-a)
    ("# **Ербол**\nКасымов Арман", "Ербол Касымов"),                                            # a heading's line break is hard
    ("| Ербол |\n| Касымов Арман |", "Ербол Касымов Арман"),                                   # (x-b)
])
def test_vii_to_x_b_not_found(text, quote):
    assert not find(text, quote).found


def test_x_a_quote_across_two_eligible_runs_is_not_found():
    assert not quotes.find(eligible("Это **итог**", " дня."), [], "Это итог дня.").found
    assert quotes.find(eligible("Это **итог** дня.", "x"), [], "Это итог дня.").match == "marks"


def test_x_c_a_four_digit_line_start_is_prose():
    r = find("2024. Год запуска", "2024. Год запуска")
    assert r.match == "exact"
    assert quotes.plain("2024. Год запуска") == "2024. Год запуска" and quotes.plain("123. Год") == "Год"


def test_x_d_a_list_item_wrapped_onto_a_second_line_is_a_known_limit():
    assert not find("- **Ербол** Касымов,\n  агент", "Ербол Касымов, агент").found      # R6-N2: it refuses, never joins
    assert find("- Ербол Касымов,\n  агент", "Ербол Касымов, агент").match == "whitespace"   # no mark inside: as before


# ---- (xi) the exact and whitespace tries keep their ranges

def test_xi_exact_and_whitespace_quotes_keep_their_ranges():
    text = "Первая строка.\nВторая   строка **жирная**."
    r = find(text, "Первая строка.")
    assert (r.match, r.byte_range, r.text) == ("exact", (0, len("Первая строка.".encode())), "Первая строка.")
    r = find(text, "Первая строка. Вторая строка")
    assert r.match == "whitespace" and r.text == "Первая строка.\nВторая   строка"
    item = {"quote": "Первая строка."}
    quotes.record(item, find(text, "Первая строка."))
    assert item == {"quote": "Первая строка.", "quote_match": "exact"}


# ---- (xiii) more than one match

def test_xiii_the_first_of_two_matches_and_the_count():
    text = "Это **итог** дня. Снова **итог** дня."
    r = find(text, "итог дня")
    assert (r.match, r.matches, r.text, r.byte_range[0]) == ("marks", 2, "**итог** дня", len("Это ".encode()))
    item = {"quote": "итог дня", "quote_found": True}
    quotes.record(item, r)
    assert (item["quote_match"], item["quote_matches"]) == ("marks", 2)
    assert quotes.counts([item, {"quote_found": True, "quote_match": "exact"}]) == {"by_marks": 1, "marks_ambiguous": 1, "by_entities": 0}


# ---- (xiv) to (xiv-d): the checks downstream

def marks_item(name, at_range):
    return {"name": name, "quote": "q", "quote_at_range": at_range, "quote_match": "marks", "quote_found": True}


def test_xiv_the_merge_guard_reads_the_plain_view_of_a_marks_quote():
    texts = quotes.check_texts(marks_item("Ербол К.", "- **Ербол Касымов** — агент"))
    assert "Ербол Касымов — агент" in texts
    assert not mergeguard.refuses("Ербол К.", texts, ["Ербол Касымов"])
    assert mergeguard.grounded("Ербол Касымов", "- **Ербол Касымов** — агент")


def test_xiv_a_a_cell_pipe_is_a_boundary_for_the_checks():
    row = "| Ербол | Касымов Арман |"
    assert find(row, "Ербол Касымов Арман").found                        # the finder may cross cells
    texts = quotes.check_texts(marks_item("Ербол К.", row))
    assert texts[1:] == ["Ербол", "Касымов Арман"]
    assert mergeguard.refuses("Ербол К.", texts, ["Ербол Касымов"])
    assert not mergeguard.refuses("Ербол К.", quotes.check_texts(marks_item("Ербол К.", "| Ербол Касымов | агент |")), ["Ербол Касымов"])
    assert mergeguard.grounded("Ербол Касымов", row)        # amendment 29's word-set grounding passes: it is not the refuser


def test_xiv_a_amendment_38_d_refuses_a_name_across_two_cells(tmp_path):
    from test_amendment38 import item, one, person
    from kos_graph.store import Store
    s = Store.open(tmp_path / "d")
    try:
        index = ObjectIndex(s)
        bare = person(index, "Ербол", "Ербол")
        across = {**item("Ербол Касымов", "Ербол"), "quote_at_range": "| Ербол | Касымов Арман |", "quote_match": "marks"}
        d = one(index, across, text="| Ербол | Касымов Арман |")
        assert d.layer != "given_name" and d.object_id != bare                     # (d): the full name stands in no piece
        assert mergeguard.grounded("Ербол Касымов", "| Ербол | Касымов Арман |")   # grounded, so amendment 29 did not refuse it
        within = {**across, "quote_at_range": "| Ербол Касымов | агент |"}
        d = one(index, within, text="| Ербол Касымов | агент |")
        assert (d.decision, d.layer, d.object_id) == ("enriched", "given_name", bare)
    finally:
        s.close()


def test_xiv_b_an_exact_quote_is_checked_as_written_and_in_its_plain_view():
    item = {"quote": "**12** ноября прошло занятие 1", "quote_match": "exact", "quote_found": True}
    assert quotes.check_texts(item) == ["**12** ноября прошло занятие 1", "12 ноября прошло занятие 1"]     # as written first
    assert quotes.check_texts({**item, "quote_match": "marks"}) == quotes.check_texts(item)
    prose = {"quote": "2024. Год запуска", "quote_match": "exact", "quote_found": True}
    assert all("2024" in t for t in quotes.check_texts(prose))                                    # a prose year stays (R5-N2)


def test_xiv_c_enter_reads_the_plain_view_of_the_quote(tmp_path):
    from test_enter import Env, batch, claim, ext_registry, person
    env = Env(tmp_path, extra_registry=[ext_registry(tmp_path)])
    good = claim(time=[{"as_written": "12 ноября", "kind": "holds_at"}], quote="**12** ноября прошло занятие 1")
    bad = claim(time=[{"as_written": "13 ноября", "kind": "holds_at"}], quote="**12** ноября прошло занятие 1")
    res = env.enter([batch("f", "x", [good], [person()], document_date="2026-11-20")])
    assert res["batches"][0]["claims"][0]["outcome"] != "refused"
    res = env.enter([batch("g", "y", [bad], [person()], document_date="2026-11-20")])
    assert res["batches"][0]["claims"][0]["reason"] == "as_written_not_in_quote"
    assert quotes.mention_in("12 ноября", "| 12 | ноября |") is False         # a cell pipe is a boundary at entry too


def test_xiv_d_a_bold_second_full_name_in_the_note_refuses_the_pair(tmp_path):
    from test_amendment38 import item, one, person
    from kos_graph.store import Store
    s = Store.open(tmp_path / "d")
    try:
        index = ObjectIndex(s)
        aliya = person(index, "Алия Нурланова", "Алия")
        d = one(index, item("Алия", "Алия"), text="**Алия** Сапарова прислала договор. Алия пришлёт фотографии.")
        assert d.decision != "enriched" and d.given_refused == "second_full_name_in_note"
        d = one(index, item("Алия", "Алия"), text="- **Алия**\n- Сапарова прислала договор.")
        assert (d.decision, d.object_id) == ("enriched", aliya)                # two list items are never neighbours
    finally:
        s.close()


# ---- a note run: the draft, the meeting date, the entry and the log (xiv, xv)

TODAY = dt.date(2026, 11, 20)
BODY = ("# Занятие\n\n1. **12** ноября — занятие 1: вводное\n\n- **Ербол Касымов** — агент\n\n"
        "Это **итог** дня. Снова **итог** дня.")
Q_DATE = "12 ноября — занятие 1: вводное"


def test_a_note_run_finds_by_marks_and_the_meeting_date_passes(tmp_path, capsys):
    from helpers import Env
    env = Env(tmp_path, level=6)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    reader = StubReader()
    raw = make_note(reader, "m39", BODY, doc_type="meeting_notes", people=["Ербол Касымов"], title="Занятие", date="12 ноября")
    answers = [answer(
        obj("m", "meeting", "Занятие", Q_DATE, match="M-REC"),
        date("d", "m", "12 ноября", "holds_at", Q_DATE),
        obj("p", "person", "Ербол Касымов", "Ербол Касымов — агент"),
        obj("c", "task", "Подвести итог дня", "итог дня"),
    )]
    capsys.readouterr()
    p = params(env.store, model_mod.InjectedSource(answers), reader)
    out = run_mod.process_note(p, content_id="sha256:" + "3" * 64, note=raw, epoch=1, file="F", modified_at="2026-11-12T12:00:00.000Z")
    err = capsys.readouterr().err
    assert out.draft is not None, (out.result, out.reason, err[-2000:])
    by_id = {i["id"]: i for i in out.draft["items"]}
    assert by_id["d"]["quote_match"] == "marks" and by_id["d"]["quote_at_range"] == "1. **12** ноября — занятие 1: вводное"
    assert by_id["p"]["quote_at_range"] == "- **Ербол Касымов** — агент"
    assert (by_id["c"]["quote_match"], by_id["c"]["quote_matches"]) == ("marks", 2)
    line = next(l for l in err.splitlines() if "QUOTES_FOUND" in l)
    assert "by_marks=4" in line and "marks_ambiguous=1" in line
    assert "ноября" not in line and "Ербол" not in line and "итог" not in line           # (xv) no quote text in the log
    dated = [c for c in out.batch["claims"] if c["relation"] == "date"]
    assert [c["value"] for c in dated] == [{"date": "12 ноября"}]                          # (xiv) the meeting date passes
    result = env.enter([out.batch], today=TODAY, run=out.run)
    assert all(c["outcome"] != "refused" for c in result["batches"][0]["claims"])
    assert not any("as_written_not_in_quote" in l for l in capsys.readouterr().err.splitlines())


def _run(tmp_path, capsys, body, answers_, cid):
    from helpers import Env
    env = Env(tmp_path, level=6)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    reader = StubReader()
    raw = make_note(reader, cid[-4:], body, doc_type="meeting_notes", title="Занятие", date="12 ноября")
    capsys.readouterr()
    p = params(env.store, model_mod.InjectedSource([answer(*answers_)]), reader)
    out = run_mod.process_note(p, content_id=cid, note=raw, epoch=1, file="F", modified_at="2026-11-12T12:00:00.000Z")
    assert out.draft is not None, (out.result, out.reason)
    return env, out


def test_xiv_b_an_exact_quote_keeps_its_meeting_date_through_a_run(tmp_path, capsys):
    q = "**12** ноября прошло занятие 1"
    env, out = _run(tmp_path, capsys, "# Занятие\n\n" + q + ".", [
        obj("m", "meeting", "Занятие", q, match="M-REC"), date("d", "m", "12 ноября", "holds_at", q)], "sha256:" + "4" * 64)
    assert {i["id"]: i for i in out.draft["items"]}["d"]["quote_match"] == "exact"
    assert [c["value"] for c in out.batch["claims"] if c["relation"] == "date"] == [{"date": "12 ноября"}]
    result = env.enter([out.batch], today=TODAY, run=out.run)
    assert all(c["outcome"] != "refused" for c in result["batches"][0]["claims"])


def test_xiv_e_a_marked_due_date_stays_in_the_batch_and_enters(tmp_path, capsys):
    q = "Сдать отчёт до 20 ноября."
    env, out = _run(tmp_path, capsys, "# Занятие\n\nСдать отчёт до **20** ноября.", [
        obj("t", "task", "Сдать отчёт", q), link("a", "assigned_to", "t", "K-0000", q),      # SPEC-103: a Task has a doer
        value("v", "t", "due_date", "20 ноября", q)], "sha256:" + "5" * 64)
    items_ = {i["id"]: i for i in out.draft["items"]}
    assert (items_["v"]["quote_match"], items_["v"]["quote_at_range"]) == ("marks", "Сдать отчёт до **20** ноября.")
    due = [c for c in out.batch["claims"] if c["relation"] == "due_date"]
    assert [c["value"] for c in due] == [{"date": "20 ноября"}] and due[0]["quote"] == "Сдать отчёт до **20** ноября."
    result = env.enter([out.batch], today=TODAY, run=out.run)
    assert all(c["outcome"] != "refused" for c in result["batches"][0]["claims"])


# ---- the staged route and the Harness route (the fixture note's `radius_m` in backticks)

Q_BACKTICK = "The parameter radius_m has the default 500."


def _draft_items(data):
    from kos_graph.store import Store
    s = Store.open(data, write=False)
    try:
        row = s.q("SELECT draft_json FROM draft_drafts ORDER BY draft_id DESC LIMIT 1")[0]
        return {i["id"]: i for i in json.loads(row["draft_json"])["items"]}
    finally:
        s.close()


def _stand(tmp_path, capsys, monkeypatch):
    from test_extraction_cli import URL, NoteLake, run as cli_run
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data = NoteLake(), str(tmp_path / "s")
    assert cli_run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert cli_run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    return lake, data


def test_the_staged_route_finds_a_backticked_quote_by_marks(tmp_path, capsys, monkeypatch):
    from test_amendment38 import _staged
    lake, data = _stand(tmp_path, capsys, monkeypatch)
    code, out, err = _staged(lake, data, capsys, tmp_path, obj("o1", "concept", "Radius parameter", Q_BACKTICK))
    assert code == 0, err[-1500:]
    i = _draft_items(data)["o1"]
    assert (i["quote_found"], i["quote_match"]) == (True, "marks") and "`radius_m`" in i["quote_at_range"]
    assert "by_marks=1" in next(l for l in err.splitlines() if "QUOTES_FOUND" in l)


def test_the_harness_route_finds_a_backticked_quote_by_marks(tmp_path, capsys, monkeypatch):
    from harness_support import HARNESS_MODELS, items, process as harness_process
    from conftest import write_stand_models
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, HARNESS_MODELS, "harness-models.toml"))
    lake, data = _stand(tmp_path, capsys, monkeypatch)
    code, out, err = harness_process(lake, data, capsys, tmp_path, {1: items(obj("o1", "concept", "Radius parameter", Q_BACKTICK)),
                                                                   2: items(changed=False)})
    assert code == 0, err[-1500:]
    i = _draft_items(data)["o1"]
    assert (i["quote_found"], i["quote_match"]) == (True, "marks") and "`radius_m`" in i["quote_at_range"]
    assert "by_marks=1" in next(l for l in err.splitlines() if "QUOTES_FOUND" in l)


def test_ix_marks_only_in_a_note_that_holds_them_is_found_exactly_as_before():
    assert find("a **b**", "**").match == "exact"
    assert quotes.plain("**") == ""
