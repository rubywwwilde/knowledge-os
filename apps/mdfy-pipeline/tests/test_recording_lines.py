"""A recording's description: a sentence that names a person gives way to the recording's own lines. Invented talks; the scenarios
are the ones of apps/server/src/RecordingLines.test.ts, so that the two copies of the rule do not drift apart."""
import copy
from types import SimpleNamespace

from memory_os.recording_lines import _inner, lines_near, names_person, own_lines, WORD, _nfc

ENGLISH = ["Hi, this is Nora.", "Hi Nora, Omar here.", "I booked the van.", "Omar, who brings the keys?", "I will, on Friday.", "Fine, no paint for now."]
RUSSIAN = ["Это Вера.", "Иван отвечает за доставку палатки.", "Кто заберёт палатку со склада?", "Я заберу палатку в субботу."]
KAZAKH = ["Бұл айсұлу.", "Айсұлу, шатырды кім әкеледі?", "Шатырды мен әкелемін, сенбіде.", "Жақсы, келістік."]
GAPPED = ["Это Нора", "А", "Ключи принесу в пятницу", "Б", "В", "Г", "Краску купим потом", "Д"]


def answer(mentions, rows, sentence):
    """"kept", or the 1-based lines (empty: the place only)."""
    names = [*[w for m in mentions for w in WORD.findall(_nfc(m))], *(w for row in rows for w in _inner(row))]
    return "kept" if not names_person(sentence, names) else [i + 1 for i in lines_near(sentence, rows, range(len(rows)), mentions)]


def test_the_invented_scenarios_of_the_specification():
    nora = ["Nora", "Omar"]
    assert answer(nora, ENGLISH, "Nora asked who brings the keys, and she will do it on Friday.") == [3, 4, 5, 6]
    assert answer(nora, ENGLISH, "Omar booked the van.") == [2, 3, 4]
    assert answer(nora, ENGLISH, "The keys come on Friday.") == [3, 4, 5]
    assert answer(nora, ENGLISH, "Omar likes tea.") == []
    assert answer(nora, ENGLISH, "Nobody will buy paint for now.") == "kept"
    assert answer(nora, ENGLISH, "Priya brings the keys.") == "kept"
    assert answer(["Иван", "Вера"], RUSSIAN, "Доставка палатки поручена Ивану.") == [1, 2, 3]
    assert answer(["Иван", "Вера"], RUSSIAN, "Вера заберёт палатку со склада в субботу.") == [2, 3, 4]
    assert answer(["Иван", "Вера"], RUSSIAN, "Палатку заберут в субботу.") == "kept"
    assert answer(["айсұлу"], KAZAKH, "Айсұлудың айтуынша, шатырды сенбіде өзі әкеледі.") == [2, 3, 4]
    assert answer(["айсұлу"], KAZAKH, "Шатырды сенбіде әкеледі.") == "kept"
    assert answer(["айсұлу"], KAZAKH, "Айсулу привезёт палатку в субботу.") == []
    assert answer(["айсұлу"], KAZAKH, "Палатку привезут в субботу.") == "kept"
    assert answer(["Нора"], GAPPED, "Нора принесёт ключи в пятницу, а краску купит потом.") == [2, 3, 4, 6, 7, 8]


def note(rows, **fields):
    source = "\n".join(rows).encode()
    spans, at = [], 0
    for row in rows:
        spans.append((at, at + len(row.encode())))
        at += len(row.encode()) + 1
    return SimpleNamespace(source=source, eligible=spans), spans, {"summary": "A talk.", "summary_points": [], "outcomes": [], "mentions": [], **fields}


def test_a_note_in_each_format_names_nobody_as_author_and_keeps_the_models_own_words():
    for format_two in (False, True):
        plan, spans, fields = note(RUSSIAN, mentions=[{"name": "Иван"}, {"name": "Вера"}], author="Вера", summary="Вера и Иван говорят о палатке и складе.",
                                   summary_points=[{"statement": "Иван отвечает за доставку палатки", "actor": "Иван", **({"at": [list(spans[1])]} if format_two else {})}],
                                   outcomes=[{"statement": "Палатку заберут в субботу", "actor": "Вера"}])
        before = copy.deepcopy(fields)
        shown, count = own_lines(plan, fields)
        assert fields == before and count == 2
        assert "author" not in shown and all("actor" not in item for item in shown["outcomes"] + shown["summary_points"])
        assert shown["summary_points"][0]["statement"] == "“Это Вера.” “Иван отвечает за доставку палатки.” “Кто заберёт палатку со склада?”"
        assert shown["outcomes"][0]["statement"] == "Палатку заберут в субботу"
        assert shown["summary"] == "“Кто заберёт палатку со склада?”"
    plan, spans, fields = note(GAPPED, mentions=[{"name": "Нора"}], summary="Нора принесёт ключи в пятницу, а краску купит потом.")
    assert own_lines(plan, fields)[0]["summary"] == "“Ключи принесу в пятницу” … “Краску купим потом”"
