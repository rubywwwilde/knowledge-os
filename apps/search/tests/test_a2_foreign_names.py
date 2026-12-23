"""SPEC-327 B5: a name that only a recording gave is found in a document's fact in whatever form the graph's model wrote it, and a word that
the document holds itself is never taken for one. One comparison does both: the word keys that find an object in a question.

Invented names, recordings and models."""

from __future__ import annotations

import pytest

from graph_fixture import Fixture, add_note, cid, range_of
from kos_search.graph import NOTES_ASKED, GraphReader, _Run
from kos_search.jobs import Consent, source_digest
from kos_search.store import Index
from test_a2_fact_line import OP, evidence_over, lines

PLAIN, HEARD, AGAIN = cid("a-document"), cid("a-recording"), cid("another-recording")
B = source_digest(HEARD)
RU, EN = "Макет для нее готов к показу.", "The mock-up waits for her crane."


@pytest.fixture
def index(tmp_path):
    made = Index(tmp_path / "idx").open()
    yield made
    made.close()


def store(folder, index, monkeypatch, said, name, task="mock-up", value="ready", *, heard=None, more=(), extra=None, again=None):
    """A document that says `said` and gives a task with a remark, and a recording that alone gives the object `name`. `more`: objects of
    other documents, `(what it says, the name)`; `again`: the name as a second recording gives it."""
    spans = add_note(index, PLAIN, [{"id": "d1", "anchor": "d-f1", "text": said}], kind="text", reader="harness")
    add_note(index, HEARD, [{"id": "c1", "anchor": "speech-s1", "text": heard or name, "family": "speech", "segments": (1, 1)}], kind="media",
             reader="speech", file_ids=("file-2",))
    g = Fixture(folder / "graph")
    g.run_row("run-d", PLAIN, "text")
    g.run_row("run-c", HEARD, "transcripts")
    subject = g.obj(task, "task", run="run-d")
    g.obj(name, run="run-c")
    for number, (text, form) in enumerate(more):
        content = cid(f"more-{number}")
        add_note(index, content, [{"id": "m1", "anchor": "m-f1", "text": text}], kind="text", reader="harness", file_ids=(f"file-m{number}",))
        g.run_row(f"run-m{number}", content, "text")
        g.obj(form, "task", run=f"run-m{number}")
    if again:
        g.run_row("run-a", AGAIN, "transcripts")
        g.obj(again, run="run-a")
    quote = said.rstrip(".")
    g.value(subject, "remark", "text", value, content=PLAIN, unit="fragment:1", byte_range=range_of(spans, "d1", quote), quote=quote)
    g.close()
    evidence_over(monkeypatch, lambda a: extra or {})
    return folder / "graph"


FOREIGN = {
    "the exact name in a task": (RU, "Айгерим Садыкова", "макет Айгерим Садыкова", "готов"),
    "a declined name in a task": (RU, "Айгерим Садыкова", "макет Айгерим Садыковой", "готов"),
    "a surname alone in a task": (RU, "Айгерим Садыкова", "макет Садыкова", "готов"),
    "a declined surname alone": (RU, "Айгерим Садыкова", "макет Садыковой", "готов"),
    "a first name alone": (RU, "Айгерим Садыкова", "макет для Айгерим", "готов"),
    "a possessive in a value": (EN, "Vera Valuova", "mock-up", "Vera Valuova's crane"),
    "a surname in a value": (EN, "Vera Valuova", "mock-up", "the crane of Valuova"),
    "the other script": (RU, "Aigerim Sadykova", "макет Садыковой", "готов"),
    "a Kazakh ending": ("Макет дайын.", "Серікбай", "макет", "Серікбайға дайын"),
    "a name between signs": (EN, "Vera Valuova", "mock-up", "crane=Valuova|ready"),
    "a short surname, as it stands": (RU, "Ли", "макет Ли", "готов"),
}
OWN = {
    "a common noun in another case": ("Подготовку плана запуска перенесли на вторник.", "план", "подготовить план запуска", "перенесли на вторник"),
    "a phrase in another case": ("Подготовку плана запуска перенесли на вторник.", "план запуска", "подготовить план запуска", "перенесли на вторник"),
    "a name that the document declines": ("Макет Айгерим Садыковой готов к показу.", "Айгерим Садыкова", "макет Айгерим Садыкова", "готов к показу"),
    "a name in a table": ("| mock-up |Valuova| ready |", "Vera Valuova", "mock-up", "Valuova ready"),
    "a year of a recorded name": ("The office budget is due in March.", "budget 2027", "office budget", "due 2027"),
}


@pytest.mark.parametrize("case", FOREIGN)
def test_a_name_that_only_a_recording_gave_is_withheld_in_every_form(tmp_path, index, monkeypatch, case):
    said, name, task, value = FOREIGN[case]
    graph = store(tmp_path, index, monkeypatch, said, name, task, value)
    assert lines(graph, index, Consent(), task).lines == []
    assert len(lines(graph, index, Consent(digests=frozenset({B})), task).lines) == 1            # with a rule for that recording it goes


@pytest.mark.parametrize("case", OWN)
def test_a_word_of_the_document_itself_is_never_foreign(tmp_path, index, monkeypatch, case):
    said, name, task, value = OWN[case]
    out = lines(store(tmp_path, index, monkeypatch, said, name, task, value), index, Consent(), task)
    assert len(out.lines) == 1 and value in out.lines[0], out.counters


def test_an_open_name_holds_a_word_only_when_its_own_note_does(tmp_path, index, monkeypatch):
    """The graph's model writes the names of a document's objects too: such a name proves nothing by itself."""
    vouched = store(tmp_path / "a", index, monkeypatch, RU, "отчёт Садыкова", "макет для отчёта", "готов", more=[("Отчёт сдан.", "сдать отчёт")])
    assert len(lines(vouched, index, Consent(), "макет для отчёта").lines) == 1
    empty = store(tmp_path / "b", index, monkeypatch, RU, "Айгерим Садыкова", "макет Садыковой", "готов", more=[("Она пришла.", "встреча с Садыковой")])
    assert lines(empty, index, Consent(), "макет Садыковой").lines == []


def test_the_notes_asked_for_a_word_are_few_and_always_the_same(tmp_path, index, monkeypatch):
    """A word of thousands of open names whose notes do not hold it must not use up the time of the graph."""
    graph = store(tmp_path, index, monkeypatch, RU, "отчёт Садыкова", "макет для отчёта", "готов", more=[("Она пришла.", f"отчёт {n}") for n in range(60)])
    asked = []
    real = _Run.note_words
    monkeypatch.setattr(_Run, "note_words", lambda self, content: asked.append(content) or real(self, content))
    seen = []
    for _ in range(2):
        asked.clear()
        assert lines(graph, index, Consent(), "макет для отчёта").lines == []
        seen.append([content for content in dict.fromkeys(asked) if content != PLAIN])
    assert seen[0] == seen[1] == [cid(f"more-{n}") for n in range(NOTES_ASKED - 1)]          # the first is the document itself


def test_a_name_heard_in_two_recordings_in_two_spellings_is_known_from_both(tmp_path, index, monkeypatch):
    graph = store(tmp_path, index, monkeypatch, EN, "Vera Valuova", "mock-up", "the crane of Valuova", again="Vera=Valuova")
    assert len(lines(graph, index, Consent(digests=frozenset({B})), "mock-up").lines) == 1
    assert len(lines(graph, index, Consent(digests=frozenset({source_digest(AGAIN)})), "mock-up").lines) == 1
    assert lines(graph, index, Consent(), "mock-up").lines == []


def test_a_first_name_and_a_surname_of_two_known_people_do_not_make_a_third_one_known(tmp_path, index, monkeypatch):
    graph = store(tmp_path, index, monkeypatch, RU, "Айгерим Садыкова", "макет Айгерим Садыковой", "готов",
                  more=[("Айгерим Нурланова пришла.", "Айгерим Нурланова"), ("Дана Садыкова пришла.", "Дана Садыкова")])
    assert lines(graph, index, Consent(), "макет Айгерим Садыковой").lines == []


def test_the_speaker_and_the_candidates_are_judged_the_same_way(tmp_path, index, monkeypatch):
    extra = {"speaker": "Айгерим Садыкова", "marks": ["identity_unresolved"], "candidates": ["Садыковой", "Дана"]}
    said = "Макет Айгерим Садыковой готов, сказала она."
    own = lines(store(tmp_path / "a", index, monkeypatch, said, "Айгерим Садыкова", extra=extra), index, Consent(), "mock-up").lines
    assert "speaker Айгерим Садыкова; candidates Садыковой" in own[0]
    # an object that a document's run gave under a name its note does not hold is no proof either
    graph = store(tmp_path / "b", index, monkeypatch, RU, "Айгерим Садыкова", extra=extra, more=[("Она пришла.", "Садыковой")])
    other = lines(graph, index, Consent(), "mock-up").lines
    assert len(other) == 1 and "Садыков" not in other[0]


def test_the_words_that_the_code_adds_to_a_date_are_no_names(tmp_path, index, monkeypatch):
    graph = store(tmp_path, index, monkeypatch, "The mock-up is ready.", "letter from no dates until on to 2027")
    seen = GraphReader(str(graph)).read(OP, "mock-up", [], index, {"versions": "all", "filters": {}}, Consent())
    assert " | no dates | " in seen.candidates[0].line


def test_a_name_in_a_large_text_is_found_wherever_it_stands(tmp_path, index, monkeypatch):
    long = "The mock-up waits. " + "Nothing new here. " * 400 + "Valuova saw it."
    out = lines(store(tmp_path, index, monkeypatch, long, "Vera Valuova", "mock-up", "seen by Valuova"), index, Consent(), "mock-up")
    assert out.counters["facts_value_withheld"] == 0


# -- a store with many recordings --------------------------------------------------------------------------------------------------------

THINGS = ("договор", "отчёт", "план", "бюджет", "график", "макет", "склад", "кран")
OF = ("аренды", "поставки", "запуска", "ремонта", "монтажа", "доставки", "проверки", "закупки")
DO = ("подготовить", "согласовать", "отправить", "проверить")
DID = ("Подготовку", "Согласование", "Отправку", "Проверку")


def test_a_documents_own_facts_stay_in_a_store_with_many_recordings(tmp_path, index, monkeypatch):
    """64 documents speak of their tasks in another form than the graph writes them ("Подготовку плана" for "подготовить план"), and only every
    fourth holds the graph's own verb; 200 recordings give people and tasks of the same words. Nothing here is known only from a recording."""
    g = Fixture(tmp_path / "graph")
    wanted = {}
    for number in range(64):
        thing, of, k = THINGS[number % 8], OF[number // 8], number % 4
        genitive = {"план": "плана", "договор": "договора", "отчёт": "отчёта", "бюджет": "бюджета", "график": "графика", "макет": "макета",
                    "склад": "склада", "кран": "крана"}[thing]
        said = f"{DID[k]} {genitive} {of} K{number} перенесли на вторник." + (f" Это нужно {DO[k]} быстро." if number // 4 % 4 == 0 else "")
        content = cid(f"doc-{number}")
        spans = add_note(index, content, [{"id": f"d{number}", "anchor": f"d-f{number}", "text": said}], kind="text", reader="harness", file_ids=(f"f-{number}",))
        g.run_row(f"run-d{number}", content, "text")
        name = f"{DO[k]} {thing} {of} K{number}"
        task = g.obj(name, "task", run=f"run-d{number}")
        quote = said.split(".")[0]
        g.value(task, "remark", "text", "перенесли на вторник", content=content, unit=f"fragment:{number + 1}", byte_range=range_of(spans, f"d{number}", quote), quote=quote)
        wanted[name] = task
    for number in range(200):
        content = cid(f"rec-{number}")
        g.run_row(f"run-r{number}", content, "transcripts")
        g.obj(f"{DO[number % 4]} {THINGS[number % 7]} на {OF[number % 5]} {number}", "task", run=f"run-r{number}")
        g.obj(f"Имя{number}бек Фамил{number}ова", run=f"run-r{number}")
        g.obj(THINGS[number % 8], "product", run=f"run-r{number}")
    g.close()
    evidence_over(monkeypatch, lambda a: {})
    withheld = 0
    for name in wanted:
        out = lines(tmp_path / "graph", index, Consent(), name)
        assert out.counters["facts_found"] >= 1
        withheld += out.counters["facts_name_withheld"] + out.counters["facts_value_withheld"]
    assert withheld == 0
