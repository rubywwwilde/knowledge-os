"""A name at the edge of a table cell is a name in the note (SPEC-069, `normalize.apart`): the converters write `<td>Name</td>`, `<br>`, `&amp;` and,
from a web page, runs with a cell's border between them, and none of these may hide a known object's name. Invented data only."""

from string import punctuation

import pytest

from memory_os.converters import docling_comparison
from memory_os.markdown_escape import escape_inline

from extraction_support import StubReader, answer, link, make_note, obj, params, registry_base, value
from helpers import Env, lake_values
from staged_support import proposal
from test_extraction_cli import QUOTE, stand  # noqa: F401
from test_extraction_run import hand_off
from test_merge_guard_decisions import add, fitem, index  # noqa: F401
from test_types_backfill import answers_dir, apply, prepared, preview
import types_support

from kos_graph.extraction import mergeguard, model, note as note_mod, quotes, run
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.normalize import keys_of, names_form, normalise
from kos_graph.inbox import backfill, fillpolicy
from kos_graph.inbox.memindex import MemIndex

NAME, PAYS = "Жанна Ким", "Жанна Ким оплатит чай"


def docling(*rows, **item):
    """A table as the default route writes it for docx, pdf, pptx and xlsx: the converter's own function."""
    return docling_comparison._table({"rows": [[cell if isinstance(cell, dict) else {"text": cell} for cell in row] for row in rows], **item})


def piped(*rows):
    """A table as the earlier readers and the csv reader write it."""
    lines = ["| " + " | ".join(escape_inline(cell).replace("\n", "<br>") for cell in row) + " |" for row in rows]
    return "\n".join([lines[0], "| " + " | ".join("---" for _ in rows[0]) + " |", *lines[1:]])


HEAD = ("Кто", "Город")
# form -> (the table, the passage a fact cites, the pieces of the table that are the source's own words when the reader gives them apart)
FORMS = {
    "docx": (docling(HEAD, (PAYS, "Алматы")), f"<td>{PAYS}</td>", None),
    "docx, two paragraphs": (piped(HEAD, ("Тимур Бекенов\n" + PAYS, "Алматы")), f"Тимур Бекенов<br>{PAYS}", None),
    "xlsx": (docling([{"text": t, "header": True} for t in HEAD], (PAYS, "Алматы"), text="A1:B2", location={"sheet": "S"}), f"<td>{PAYS}</td>", None),
    "csv": (piped(("#", "A", "B"), ("1", "Тимур Бекенов\n" + PAYS, "Алматы")), f"Тимур Бекенов<br>{PAYS}", None),
    "pdf": (docling(({"text": PAYS, "colspan": 2},), ("Город", "Алматы")), f'<td colspan="2">{PAYS}</td>', None),
    "pptx": (docling(({"text": PAYS, "header": True, "rowspan": 2}, "Алматы"), HEAD), f'<th rowspan="2">{PAYS}</th>', None),
    "html": (piped(HEAD, ("чай оплатит Жанна Ким", "Алматы")), "чай оплатит Жанна Ким", (*HEAD, "чай оплатит Жанна Ким", "Алматы")),
}


def table_note(reader, seed, body, pieces=None):
    raw = make_note(reader, seed, body)
    if pieces:                      # a web page's own words are the eligible runs, the table's signs between them are not
        note, at, runs = reader.notes[raw], reader.notes[raw]["eligible_start"], []
        for piece in pieces:
            at = note["source"].index(piece.encode(), at)
            runs.append((at, at + len(piece.encode())))
            at = runs[-1][1]
        note["eligible_runs"] = runs
    return raw


def enter(env, epoch, body, quote, pieces, items=None, note=7):
    reader = StubReader()
    text = answer(*items or (obj("p", "person", NAME, quote), obj("t", "task", "оплатить чай", quote), link("a", "assigned_to", "t", "p", quote),
                             value("v", "p", "role", "бухгалтер", quote)))
    p = params(env.store, model.InjectedSource([text]), reader)
    outcome = run.process_note(p, content_id="sha256:" + str(note) * 64, note=table_note(reader, f"{note}:{epoch}", body, pieces), epoch=epoch,
                               file=f"F{note}", modified_at="2026-11-03T12:00:00Z", get_object=env.client.get_object)
    assert outcome.result == "handoff", outcome
    hand_off(env, p, outcome)


def people(env):
    return [r["lake_id"] for r in env.store.q("SELECT lake_id FROM idx_objects WHERE type_key='person' AND owner=0")]


def values_of(env, object_id, name):
    view = env.lake.t_get_object(object_id)
    return next((p["propertyId"], p["values"]) for group in (view["properties"], view["extraProperties"]) for p in group if p["name"] == name)


@pytest.mark.parametrize("form", FORMS)
def test_a_note_with_a_table_entered_again_makes_no_second_person_and_leaves_the_owners_changes(tmp_path, form):
    env = Env(tmp_path)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", run=None, owner=True)
    enter(env, 1, *FORMS[form])
    known, = people(env)
    task = env.store.one("SELECT lake_id FROM idx_objects WHERE type_key='task'")["lake_id"]
    assert lake_values(env, task, "Assigned to") == [NAME] and lake_values(env, known, "Role") == ["бухгалтер"]
    prop, held = values_of(env, task, "Assigned to")
    env.lake.t_remove_value(task, held[0]["relationId"])
    prop, held = values_of(env, known, "Role")
    env.lake.t_replace_value(known, held[0]["relationId"], {"text": "главный бухгалтер", "formatId": "system:plaintext"})
    enter(env, 2, *FORMS[form])
    assert people(env) == [known]
    assert lake_values(env, task, "Assigned to") == [] and lake_values(env, known, "Role") == ["главный бухгалтер"]


COLUMNS = ("№", "Фамилия", "Имя", "Отчество", "Должность", "Поручение")
STAFF = (("Омарова Асель Бериковна", "бухгалтер", "сдать отчёт"), ("Тлеубаев Нурлан Ерланович", "водитель", "встретить гостей"),
         ("Лазарева Ольга Павловна", "секретарь", "вести протокол"))
DUTY = (("Тлеубаев Нурлан Ерланович", "", "открыть зал"), ("Омарова Асель Бериковна", "", "закрыть зал"))


def staff_list(form, people):
    """A list with the parts of a name in columns of their own, as the default route writes it from each source, and what a model says of it:
    the full names, each with its row for a passage."""
    rows = [(str(n), *name.split(), role, task) for n, (name, role, task) in enumerate(people, 1)]
    sheet = {"text": f"A1:F{len(rows) + 1}", "location": {"sheet": "S"}} if form == "xlsx" else {}
    body = ("# Slide 1\n\n" if form == "pptx" else "") + docling([{"text": t, "header": True} for t in COLUMNS], *rows, **sheet)
    items = []
    for n, ((name, role, task), row) in enumerate(zip(people, rows)):
        quote = "\n".join(f"<td>{cell}</td>" for cell in row)
        items += [obj(f"p{n}", "person", name, quote), obj(f"t{n}", "task", task, quote), link(f"a{n}", "assigned_to", f"t{n}", f"p{n}", quote),
                  *([value(f"v{n}", f"p{n}", "role", role, quote)] if role else [])]
    return body, items


@pytest.mark.parametrize("form", ["xlsx", "pdf", "pptx"])
def test_a_list_with_the_name_in_columns_keeps_one_person_each_and_the_owners_changes_over_three_presses(tmp_path, form):
    env = Env(tmp_path)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", run=None, owner=True)
    ids = lambda kind: {r["name"]: r["lake_id"] for r in env.store.q("SELECT name, lake_id FROM idx_objects WHERE type_key=? AND owner=0", (kind,))}
    for press in (1, 2, 3):
        for note, people_of in enumerate((STAFF, DUTY), 1):                      # "Update graph" with every note entered again
            body, items = staff_list(form, people_of)
            enter(env, press, body, None, None, items, note)
        assert len(people(env)) == len(STAFF) and set(ids("person")) == {name for name, *_ in STAFF}, press
        persons, tasks = ids("person"), ids("task")
        if press == 1:
            accountant, driver, _ = (name for name, *_ in STAFF)
            assert lake_values(env, tasks["сдать отчёт"], "Assigned to") == [accountant] and lake_values(env, persons[driver], "Role") == ["водитель"]
            _, held = values_of(env, tasks["сдать отчёт"], "Assigned to")
            env.lake.t_remove_value(tasks["сдать отчёт"], held[0]["relationId"])
            _, held = values_of(env, persons[driver], "Role")
            env.lake.t_replace_value(persons[driver], held[0]["relationId"], {"text": "главный смотритель", "formatId": "system:plaintext"})
        assert lake_values(env, tasks["сдать отчёт"], "Assigned to") == [], press
        assert lake_values(env, persons[driver], "Role") == ["главный смотритель"], press
        assert lake_values(env, tasks["закрыть зал"], "Assigned to") == [accountant], press


def refused(name, text, forms=None):
    """The merge guard's answer for a pick of a known object of these forms, the text being both the note and the quote."""
    return mergeguard.refuses(name, quotes.check_texts({"quote": text}), forms or [name], text=text)


def stands(text):
    """Whether the known name stands in the quote: what decides a pick whose own name has no key of the known object's."""
    return not mergeguard.refuses("Жанна Омарова", quotes.check_texts({"quote": text}), [NAME], text=text)


def test_no_sign_that_a_converter_writes_beside_a_name_hides_it():
    """Each ASCII punctuation mark of a source beside the name, as both table writers write it. `+`, `$` and `^` are no marks of a table and may
    be a name's own (`C++`): they stay in the word, as before."""
    for sign in set(punctuation) - set("+$^"):
        for table in (docling((sign + NAME + sign, "Алматы")), piped((sign + NAME + sign, "Алматы"))):
            assert not refused(NAME, table) and stands(table), table
    for text in (f"|{NAME}|Алматы|", f"=={NAME}== и ~~план~~", f">{NAME}: да", f"[[{NAME}|она]]", f"от {NAME}<ivan@example.org>", f"<{NAME}>",
                 f'<a id="s1"></a>{NAME}'):
        assert not refused(NAME, text) and stands(text), text
    assert not refused("Сад & Вода", docling(("Сад & Вода", "Тараз"))) and names_form(docling((NAME, "Алматы")), NAME)


@pytest.mark.parametrize("name, text", [
    (NAME, docling(("Тимур Бекенов", "Алматы"))),                                 # not in the text
    (NAME, docling(("Жанна", "Алматы"))),                                         # half a name
    (NAME, docling(("Жанна",), ("Ким",))),                                        # in two rows
    (NAME, docling(("Жанна Омарова", "Арман Ким"))), (NAME, docling(("Жанна", "Арман Ким"))),     # another person's word in the cell
    ("Ким Жанна Маратовна", docling(("Ким", "Жанна", "Бериковна"))),              # a word of the name in no cell
    ("C", docling(("C++", "Java"))), ("C++", docling(("C", "Java"))),
    ("rowspan", docling(("Жанна", {"text": "Ким", "colspan": 2}))),               # an attribute the table does not have
])
def test_a_name_that_the_note_does_not_hold_stays_refused(name, text):
    assert refused(name, text)


def test_the_cells_of_one_row_that_hold_a_names_words_and_no_other_word_are_the_name():
    for row in (("Жанна", "Ким"), ("7", "Ким", "Жанна", "бухгалтер"), ("Ким", {"text": "Жанна", "colspan": 2}), ("Арман Ким", "Жанна", "Ким")):
        assert not refused(NAME, docling(HEAD, row)), row
        assert not stands(docling(HEAD, row)), row                                # a quote names a person in one cell only
    assert not refused(NAME, docling(HEAD, ("Ким", "Жанна")).replace("</tr>\n", ""))                 # HTML lets a row go without its end


def test_text_in_angle_brackets_that_is_no_tag_stays_and_no_key_changes():
    assert not refused("Иван Петров", "<Иван Петров>") and not refused("ivan@example.org", "Почта <ivan@example.org>")
    assert mergeguard.grounded("b", "a < b") and not refused("td", "пишется \\<td>") and not refused("a=b", "a=b")
    assert not refused("E=mc2", docling(("E=mc2", "Тараз"))) and refused("E=mc2", docling(("E", "Тараз"))) and refused("<br>", docling(("E", "Тараз")))
    assert (normalise("<td>Жанна"), keys_of("C++"), keys_of("C")) == ("<td>жанна", ("c++", "c+"), ("c", "c"))


@pytest.mark.parametrize("form", FORMS)
def test_the_known_person_of_a_cell_is_shown_to_the_model_and_an_alias_there_is_kept(index, form):  # noqa: F811
    known, other = add(index, "person", NAME), add(index, "person", "Мадина Сарсенова")
    body, quote, pieces = FORMS[form]
    reader = StubReader()
    items = [obj("o", "person", "Жанна Омарова", quote, match="K-0001"), obj("c", "organization", "Акимат Алматы", quote, aliases=["Алматы"])]
    p = params(index.store, model.InjectedSource([answer(*items)]), reader)
    raw = table_note(reader, "n", body, pieces)
    outcome = run.process_note(p, content_id="sha256:" + "8" * 64, note=raw, epoch=1, file="F", modified_at=None)
    block = index.store.one("SELECT text FROM draft_blocks WHERE run=? AND block='candidates'", (outcome.run,))["text"]
    assert known.name in block and other.name not in block
    named = {i["name"]: i for i in outcome.draft["items"] if i["kind"] == "object"}
    assert named["Жанна Омарова"]["decision"] == "enriched" and named["Акимат Алматы"]["alias_forms"] == ["Алматы"]


@pytest.mark.parametrize("table", [docling, piped])
def test_a_name_with_an_ampersand_is_read_where_the_note_writes_it_as_a_reference_or_escaped(index, table):  # noqa: F811
    body = table(("Сад & Вода", "Лён & Ко"), ("Дела", "Лён & Ко оплатит чай"))
    row, plan = (next(line for line in body.split("\n") if words in line) for words in ("Вода", "оплатит"))
    fill = fillpolicy.decide([fitem("b", "organization", "ТОО Лён", row, aliases=["Лён & Ко"])], MemIndex(index.store, registry_base()), text=body)
    assert fill.alias_forms["b.b"] == ["Лён & Ко"]
    reader = StubReader()
    text = answer(obj("g", "product", "Сад & Вода", row), obj("o", "organization", "ТОО Лён", row, aliases=["Лён & Ко"]), obj("t", "task", "оплатить чай", plan),
                  link("a", "assigned_to", "t", "o", plan, doer_text="Лён & Ко"))
    outcome = run.process_note(params(index.store, model.InjectedSource([text]), reader), content_id="sha256:" + "9" * 64,
                               note=make_note(reader, "n", body), epoch=1, file="F", modified_at=None)
    named = {i["name"]: i for i in outcome.draft["items"] if i["kind"] == "object"}
    assert named["ТОО Лён"]["alias_forms"] == ["Лён & Ко"]
    ref = next(o["ref"] for o in outcome.batch["objects"] if o["name"] == "Сад & Вода")
    assert any(c["relation"] == "mentioned_in" and c["subject"] == {"ref": ref} for c in outcome.batch["claims"])      # else `product_not_named`
    assert not any("doer_not_named" in fact["evidence"]["marks"] for fact in outcome.draft["claimEvidence"]["facts"])


def test_the_runs_of_a_web_page_are_parted_for_names_only():
    table = piped(HEAD, (NAME, "Алматы"))
    source = f"{table}\n\n**Мади**на и O\\`Нил".encode()
    pieces, runs, at = (*HEAD, NAME, "Алматы", "Мади", "на и O", "`Нил"), [], 0
    for piece in pieces:
        at = source.index(piece.encode(), at)
        runs.append((at, at + len(piece.encode())))
        at = runs[-1][1]
    read = note_mod._eligible(source, {"eligible_runs": runs})
    assert read.text == "".join(pieces)                                           # what the digest and the model's text are made of
    assert "| Жанна Ким | Алматы |" in read.for_names and "Мадина и O`Нил" in read.for_names and "---" in read.for_names
    masked = note_mod._eligible("Ким ![Жанна](a.png) план".encode(), {"eligible_runs": [(0, 6), (27, 36)]})
    assert "Жанна" not in masked.for_names and "Ким" in masked.for_names          # a word outside the runs is not read
    # a name over two columns of a web page is read as in the same table of a csv file, where amendment 29's word rule asks for no single cell
    columns = note_mod._eligible("| Жанна | Ким |".encode(), {"eligible_runs": [(2, 12), (15, 21)]})
    assert columns.text == "ЖаннаКим" and mergeguard.grounded(NAME, columns.for_names) == mergeguard.grounded(NAME, piped(("Жанна", "Ким"))) == True  # noqa: E712


CELLS = (*HEAD, NAME, "Алматы", "Р. Оспан", "Мадине Сарсеновой")


@pytest.mark.parametrize("table, pieces", [(docling, None), (piped, CELLS)])
def test_a_run_and_a_backfill_look_for_the_known_objects_of_the_cells(index, table, pieces):  # noqa: F811
    """`Р. Оспан` is found by its key alone (a sentence ends at its full stop), `Мадине Сарсеновой` by its stems alone."""
    names = (NAME, "Р. Оспан", "Мадина Сарсенова")
    named = {add(index, "person", name).object_id for name in names}
    for n in range(70):
        add(index, "person", f"Участник номер{n}")
    reader = StubReader()
    raw = table_note(reader, "n", table(CELLS[:2], CELLS[2:4], CELLS[4:]), pieces)
    outcome = run.process_note(params(index.store, model.InjectedSource([answer(obj("t", "task", "оплатить чай", NAME))]), reader),
                               content_id="sha256:" + "8" * 64, note=raw, epoch=1, file="F", modified_at=None)
    block = index.store.one("SELECT text FROM draft_blocks WHERE run=? AND block='candidates'", (outcome.run,))["text"]
    assert all(name in block for name in names) and "Участник" not in block
    text = note_mod._eligible(reader.notes[raw]["source"], reader.notes[raw]).for_names
    asked = backfill.BackfillItem("c", "n", 1, "none", {"items": []}, "0.1", ("d",), ["person"])
    _lines, labels, _cut = backfill.known_block(index.store, index, registry_base(), asked, text, None)
    assert {labels[f"K-000{n}"] for n in (1, 2, 3)} == named                      # the objects the text names come first


def test_a_backfill_looks_for_names_in_the_parted_runs(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    seen, eligible, known, decide = [], note_mod._eligible, backfill.known_block, fillpolicy.decide

    def parted(source, read):
        out = eligible(source, read)
        out.for_names = out.text + " | край"
        return out
    monkeypatch.setattr(note_mod, "_eligible", parted)
    monkeypatch.setattr(backfill, "known_block", lambda *a, **k: seen.append(a[4]) or known(*a, **k))
    monkeypatch.setattr(fillpolicy, "decide", lambda *a, **k: seen.append(k["text"]) or decide(*a, **k))
    out, _ = apply(lake, data, capsys, preview(lake, data, capsys)["digest"], "--answer-dir",
                   answers_dir(tmp, answer(obj("o1", "supplier", "Kestrel Supply Desk", QUOTE))))
    assert out["backfills"]["done"] == 1 and len(seen) >= 2 and all(text.endswith(" | край") for text in seen)


def test_a_fill_takes_the_known_person_of_a_cell(index):  # noqa: F811
    known = add(index, "person", NAME)
    out = fillpolicy.decide([fitem("a", "person", NAME, f"<td>{NAME}</td>")], MemIndex(index.store, registry_base()), text=docling(HEAD, (NAME, "Алматы")))
    assert out.decisions["b.a"].object_id == known.object_id and out.decisions["b.a"].layer == "rule"


@pytest.mark.parametrize("form", ["csv", "html"])
def test_a_new_type_filled_from_tables_gives_one_object(tmp_path, capsys, monkeypatch, form):
    """Three notes name one thing in a cell, then its type is accepted. The stored text of a web page has nothing between its cells."""
    thing, person = "Газель Соболь", "Ирина Веснина"

    def note(reader, seed, _body, **_more):
        cells = ("Машина", "Город", thing, "Алматы", person, f"Тараз {seed}")
        return table_note(reader, seed, piped(cells[:2], cells[2:4], cells[4:]), cells if form == "html" else None)
    monkeypatch.setattr(types_support, "make_note", note)
    monkeypatch.setattr(types_support, "quotes", lambda _concept: (thing, person))
    monkeypatch.setattr(types_support, "proposal", lambda key, level, _name, _definition, quote: proposal(key, level, "Vehicle", "A car or a truck.", quote))
    env, data = types_support.make_stand(tmp_path, [thing] * 3, with_link=False)
    types_support.accept_all(data, env.lake, capsys, link=False)
    shown = types_support.preview(data, env.lake, capsys)
    out, _ = types_support.apply(data, env.lake, capsys, shown["digest"], "--no-backfill")
    assert [r["name"] for r in types_support.rows(data, "SELECT name FROM idx_objects WHERE type_key='vehicle'")] == [thing]
    assert (out["fills"]["new"], out["fills"]["enriched"]) == (1, 2) == (shown["from_draft"]["objects_new"], shown["from_draft"]["objects_matched"])
