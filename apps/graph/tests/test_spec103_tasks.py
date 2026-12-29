"""SPEC-103 parts A, D(d) and F (AC-1, AC-2, AC-11 and the module's tests of the prompts and versions): a Task has a doer and the host checks it.

Invented case notes of `scenarios/graph-quality/` and `scenarios/task-doers/` are the fixtures of the unit tests of `taskcheck.check` and
`taskcheck.turns`; checking runs with injected answers carry the same rules through the direct route and the Harness route. No network."""

import json
from pathlib import Path

import pytest

from kos_graph import log, registry
from kos_graph.extraction import EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION, ROUTE_VERSION_PART, extractor_version, prompt as prompt_mod, taskcheck
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.note import EligibleText, Segment
from kos_graph.extraction import quotes
from kos_graph.harness import passes, route as route_mod
from kos_graph.store import Store

from extraction_support import link, obj, value
from harness_support import Q2, events, good, items, process, stand, write  # noqa: F401  (stand: the fixture)
from staged_support import links, roots
from test_extraction_cli import CID, QUOTE, URL, last, run
import test_extraction_cli as cli_support

SCENARIOS = Path(__file__).resolve().parents[1] / "scenarios"
TELEGRAM = "graph-quality/telegram-promise.md"


def body_of(name: str) -> str:
    text = (SCENARIOS / name).read_text(encoding="utf-8")
    return text.split("---\n", 2)[2] if text.startswith("---\n") else text


def eligible_of(name: str) -> EligibleText:
    text = body_of(name)
    return EligibleText(text, [Segment(0, 0, text)], "x")


def range_of(eligible, quote: str):
    found = quotes.find(eligible, [], quote)
    assert found.found, quote
    return list(found.byte_range)


class Case:
    """A store with the owner (Даурен Альжанов, alias Даурен) and the registry; the items of one answer and their quotes' ranges."""

    def __init__(self, tmp_path, note: str, known=()):
        self.store = Store.open(tmp_path / "d")
        self.index = ObjectIndex(self.store)
        self.registry = registry.load_with_base([])
        with self.store.tx():
            self.owner = self.index.add_object("person", "Даурен Альжанов", ["Даурен"], run=None, owner=True)
            self.known = {label: self.index.add_object(type_, name, list(aliases), run=None) for label, type_, name, aliases in known}
        self.labels = {"K-0000": self.owner.object_id, **{label: k.object_id for label, k in self.known.items()}}
        self.eligible = eligible_of(note)
        self.items = []

    def add(self, *rows):
        self.items += [dict(r) for r in rows]
        return self

    def ranges(self):
        return {i["id"]: range_of(self.eligible, i["quote"]) for i in self.items if "quote" in i and "nowhere" not in i["quote"]}

    def check(self, mentions=()):
        return taskcheck.check(self.items, ranges=self.ranges(), registry=self.registry, labels=self.labels, index=self.index,
                               eligible=self.eligible, mentions=mentions)

    def dropped(self, mentions=()):
        return dict(self.check(mentions).drops)


def task(ident, name, quote, match="new"):
    return obj(ident, "task", name, quote, match=match)


# ---- A1, A2: the prompts ----------------------------------------------------------------------------------------------------------

def test_the_tasks_paragraph_is_in_the_four_prompts_exactly_once_and_the_roots_prompt_has_the_what_alone():
    assert prompt_mod.TASKS == prompt_mod.TASKS_WHAT + " " + prompt_mod.TASKS_LINK and "\n" not in prompt_mod.TASKS
    assert prompt_mod.TASKS_WHAT.startswith("Tasks. A Task is one action that a definite doer took on") and \
        prompt_mod.TASKS_WHAT.endswith("When the note names no doer, give no Task item.")
    assert prompt_mod.TASKS_LINK.startswith("Every Task item has an assigned_to link to its doer, K-0000 for the owner's own to-do") and \
        "the owner's own words or his to-do list." in prompt_mod.TASKS_LINK
    assert prompt_mod.PROMPT.count(prompt_mod.TASKS) == 1 and prompt_mod.LINKS_PROMPT.count(prompt_mod.TASKS) == 1
    assert passes.template(review=False, backfill=False).count(prompt_mod.TASKS) == 1
    assert passes.template(review=True, backfill=False).count(prompt_mod.TASKS) == 1
    assert prompt_mod.ROOTS_PROMPT.count(prompt_mod.TASKS_WHAT) == 1 and prompt_mod.ROOTS_PROMPT.count(prompt_mod.TASKS_LINK) == 0
    for text in (prompt_mod.SUBTYPES_PROMPT, prompt_mod.BACKFILL_PROMPT, prompt_mod.SECOND_LOOK_PROMPT):
        assert "Tasks. A Task" not in text
    for backfill in (False, True):
        for review in (False, True):
            assert (prompt_mod.TASKS in passes.template(review=review, backfill=backfill)) is (not backfill)


def test_the_tasks_paragraph_stands_where_the_specification_puts_it():
    blocks = prompt_mod.PROMPT.split("\n\n")
    names = next(n for n, b in enumerate(blocks) if b.startswith("Names. "))
    assert blocks[names + 1] == prompt_mod.TASKS
    blocks = prompt_mod.LINKS_PROMPT.split("\n\n")
    quote = next(n for n, b in enumerate(blocks) if b.startswith("Every item has a `quote`"))
    assert blocks[quote - 1] == prompt_mod.TASKS
    blocks = prompt_mod.ROOTS_PROMPT.split("\n\n")
    names = next(n for n, b in enumerate(blocks) if b.startswith("Names. "))
    assert blocks[names + 1] == prompt_mod.TASKS_WHAT
    head = passes.template(review=False, backfill=False).split("\n\n")
    assert head[head.index(passes.ATTRIBUTION) + 1] == prompt_mod.TASKS


def test_the_review_task_line_is_the_last_bullet_of_a_review_that_is_not_a_backfill():
    line = passes.REVIEW_TASK_TASKS
    assert line.startswith("- Check every Task item by the Tasks rules above: delete a Task that is advice, an option, a heading, a deal, or an action only")
    assert line.endswith("owner_task_from_assistant, write the Task again only with such a link.")
    review = passes.template(review=True, backfill=False)
    assert passes.REVIEW_TASK + "\n" + line in review and review.count(line) == 1
    assert line not in passes.template(review=True, backfill=True) and line not in passes.template(review=False, backfill=False)
    assert passes.REVIEW_TASK in passes.template(review=True, backfill=True)


def test_the_review_files_text_names_the_three_reasons():
    text = passes.REVIEW_FILES
    assert ("quote_not_found (the quote does not occur in SOURCE.md within one stretch), task_without_doer (a new Task with no assigned_to link; "
            "it left with its links, values and dates, which carry the same reason), owner_task_from_assistant (an assigned_to to K-0000 whose "
            "quote and whose Task's quote both lie in an AI assistant's turns of a chat); answer_cut") in text


def test_the_type_worth_paragraph_is_in_the_three_prompts_that_offer_a_type():
    worth = prompt_mod.TYPE_WORTH
    assert worth.startswith("A new type is for a kind of thing with its own identity") and worth.endswith("propose no type for it.")
    assert prompt_mod.PROMPT.count(worth) == 1 and prompt_mod.ROOTS_PROMPT.count(worth) == 1
    assert passes.template(review=False, backfill=False).count(worth) == 1 and passes.template(review=True, backfill=False).count(worth) == 1
    assert worth not in passes.template(review=False, backfill=True)
    blocks = prompt_mod.PROMPT.split("\n\n")
    assert blocks[next(n for n, b in enumerate(blocks) if b.startswith("If nothing fits")) + 1] == worth
    blocks = prompt_mod.ROOTS_PROMPT.split("\n\n")
    assert blocks[next(n for n, b in enumerate(blocks) if b.startswith("If the note names a thing that matters")) + 1] == worth
    blocks = passes.template(review=False, backfill=False).split("\n\n")
    assert blocks[blocks.index(passes.TYPES) + 1] == worth


def test_the_versions():
    assert (EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION, ROUTE_VERSION_PART) == ("2.14", "3.14", ".9")
    assert extractor_version(False) == "2.14" and extractor_version(True) == "3.14" and extractor_version(True, "harness") == "3.14.9"


# ---- A3: the doer is grounded -----------------------------------------------------------------------------------------------------

def test_a_link_to_a_person_whose_quotes_do_not_name_him_is_dropped_in_a_note_without_turns(tmp_path):
    case = Case(tmp_path, "task-doers/meeting-promise.md")
    promise = "Tobin Vale promised to send the signed venue contract to Mira by Friday, 15 January."
    agreed = "The hall at Cedar Row is free on 6 March."          # names neither Ansel nor anyone else
    case.add(obj("p1", "person", "Tobin Vale", promise), obj("p2", "person", "Ansel Grove", "Present: Mira Holt, Tobin Vale, Ansel Grove."),
             task("t1", "send the signed venue contract", promise), task("t2", "print the posters", agreed),
             link("l1", "assigned_to", "t1", "p1", promise), link("l2", "assigned_to", "t2", "p2", agreed))
    assert case.check().turns == 0
    assert case.dropped() == {}      # SPEC-326: a doer the quote does not name no longer drops the link; the evidence marks it


def test_a_declined_form_of_the_doer_grounds_the_link(tmp_path):
    case = Case(tmp_path, "graph-quality/deal-not-task.md")
    sent = "Я пришлю Ерлану Бекетову term sheet до пятницы, 29 января."
    case.add(obj("p1", "person", "Ерлан Бекетов", "Ерлан Бекетов готов войти в раунд Qadam AI на $40 000"), task("t1", "прислать term sheet", sent),
             link("l1", "assigned_to", "t1", "p1", sent))
    assert case.dropped() == {}


def test_a_link_to_the_owner_is_never_dropped_for_grounding(tmp_path):
    case = Case(tmp_path, "task-doers/owner-todo.md")
    todo = "To do tomorrow: call the notary about the lease renewal."
    case.add(task("t1", "call the notary", todo), link("l1", "assigned_to", "t1", "K-0000", todo))
    assert case.dropped() == {}
    case.add(obj("p9", "person", "Даурен Альжанов", todo, match="K-0000"), link("l2", "assigned_to", "t1", "p9", todo))
    assert case.dropped() == {}


def test_a_link_to_an_organisation_is_not_checked_and_it_counts_as_a_doer(tmp_path):
    case = Case(tmp_path, "task-doers/meeting-promise.md")
    agreed = "We agreed that Ansel will print the posters once the contract is signed."
    case.add(obj("g1", "organization", "Cedar Row Hall", "The hall at Cedar Row is free on 6 March."), task("t2", "print the posters", agreed),
             link("l2", "assigned_to", "t2", "g1", agreed))
    assert case.dropped() == {}


def test_a_label_to_a_known_person_is_checked_by_the_known_forms(tmp_path):
    case = Case(tmp_path, "task-doers/meeting-promise.md", known=[("K-0004", "person", "Tobin Vale", ())])
    promise = "Tobin Vale promised to send the signed venue contract to Mira by Friday, 15 January."
    case.add(task("t1", "send the signed venue contract", promise), link("l1", "assigned_to", "t1", "K-0004", promise))
    assert case.dropped() == {}
    other = "The hall at Cedar Row is free on 6 March."
    case.add(task("t2", "print the posters", other), link("l2", "assigned_to", "t2", "K-0004", other))
    assert case.dropped() == {}      # SPEC-326: a doer the quote does not name no longer drops the link; the evidence marks it


def test_the_speakers_of_a_chat_ground_a_link_that_names_no_one(tmp_path):
    case = Case(tmp_path, TELEGRAM)
    asked, promised = "Настроишь запись к первому занятию?", "Да, к 3 февраля всё поставлю и проверю"
    sent = "Тогда ссылку на трансляцию пришлю до пятницы"
    case.add(obj("p1", "person", "Ерлан Бекетов", "Ерлан: Даурен, привет."), task("t1", "настроить запись занятий", promised),
             task("t2", "прислать ссылку на трансляцию", sent), link("l1", "assigned_to", "t1", "p1", asked),
             link("l2", "assigned_to", "t2", "K-0000", sent))
    checked = case.check()
    assert checked.drops == [] and checked.turns == 4
    # outside a chat the same quotes ground nothing
    plain = Case(tmp_path / "plain", "graph-quality/deal-not-task.md")
    plain.add(obj("p1", "person", "Ерлан Бекетов", "Деньги — после подписания."), task("t1", "настроить запись", "Деньги — после подписания."),
              link("l1", "assigned_to", "t1", "p1", "Деньги — после подписания."))
    assert plain.dropped() == {}      # SPEC-326: a doer the quote does not name no longer drops the link; the evidence marks it


def test_a_chat_speaker_grounds_only_when_a_quote_lies_in_a_turn(tmp_path):
    text = "Заметка перед чатом: настроить запись.\n\n[2027-01-24 10:02] Ерлан: привет\n[2027-01-24 10:05] Даурен: хорошо\n"
    case = Case(tmp_path, TELEGRAM)
    case.eligible = EligibleText(text, [Segment(0, 0, text)], "x")
    case.add(obj("p1", "person", "Ерлан Бекетов", "привет"), task("t1", "настроить запись", "Заметка перед чатом: настроить запись."),
             link("l1", "assigned_to", "t1", "p1", "Заметка перед чатом: настроить запись."))
    assert case.dropped() == {}      # SPEC-326: a doer the quote does not name no longer drops the link; the evidence marks it


def test_a_person_who_is_not_a_speaker_is_not_grounded_by_a_quote_in_another_speakers_turn(tmp_path):
    promised = "Да, к 3 февраля всё поставлю и проверю"      # Ерлан's turn; the linked person speaks nowhere and no quote names him
    case = Case(tmp_path, TELEGRAM)
    case.add(obj("p1", "person", "Марат Сериков", promised), task("t1", "настроить запись занятий", promised),
             link("l1", "assigned_to", "t1", "p1", promised))
    assert case.dropped() == {}      # SPEC-326: a doer the quote does not name no longer drops the link; the evidence marks it
    speaker = Case(tmp_path / "speaker", TELEGRAM)
    speaker.add(obj("p1", "person", "Ерлан Бекетов", promised), task("t1", "настроить запись занятий", promised),
                link("l1", "assigned_to", "t1", "p1", promised))
    assert speaker.dropped() == {}


# ---- A3: the owner and an assistant's turns ---------------------------------------------------------------------------------------

def assistant_case(tmp_path):
    case = Case(tmp_path, "graph-quality/assistant-chat.md")
    case.add(obj("a1", "product", "ChatGPT", "**ChatGPT:** Вот что я бы сделал:"))
    return case


def test_an_owner_link_from_the_assistants_turn_is_dropped_and_the_task_goes_with_it(tmp_path):
    case = assistant_case(tmp_path)
    advice = "Попроси трёх выпускников потока 4 записать короткие видеоотзывы."
    own = "Завтра сам напишу трём выпускникам потока 4 про видеоотзывы."
    case.add(task("t1", "записать видеоотзывы", advice), link("l1", "assigned_to", "t1", "K-0000", advice),
             value("v1", "t1", "due_date", "завтра", advice),
             task("t2", "написать трём выпускникам потока 4 про видеоотзывы", own), link("l2", "assigned_to", "t2", "K-0000", own))
    checked = case.check()
    assert dict(checked.drops) == {"l1": "owner_task_from_assistant", "t1": "task_without_doer", "v1": "task_without_doer"}
    assert checked.turns == 4 and checked.tasks == 2


def test_one_quote_in_the_owners_turn_keeps_the_link(tmp_path):
    case = assistant_case(tmp_path)
    advice = "Попроси трёх выпускников потока 4 записать короткие видеоотзывы."
    own = "Отзывы — хорошая мысль."
    case.add(task("t1", "записать видеоотзывы", advice), link("l1", "assigned_to", "t1", "K-0000", own))
    assert case.dropped() == {}
    case.add(task("t3", "tmpl", advice, match="K-0004"), link("l3", "assigned_to", "t3", "K-0000", advice))   # a known task is not rule 2's
    assert "l3" not in case.dropped()


def test_without_a_product_item_no_turn_is_an_assistants(tmp_path):
    case = Case(tmp_path, "graph-quality/assistant-chat.md")
    advice = "Попроси трёх выпускников потока 4 записать короткие видеоотзывы."
    case.add(task("t1", "записать видеоотзывы", advice), link("l1", "assigned_to", "t1", "K-0000", advice))
    assert case.dropped() == {} and case.check().turns == 4


def test_a_known_product_named_by_a_label_makes_an_assistants_turn(tmp_path):
    case = Case(tmp_path, "graph-quality/assistant-chat.md", known=[("K-0005", "product", "ChatGPT", ())])
    advice = "Попроси трёх выпускников потока 4 записать короткие видеоотзывы."
    case.add(task("t1", "записать видеоотзывы", advice), link("l1", "assigned_to", "t1", "K-0000", advice),
             link("l5", "mentioned_in", "K-0005", "C-NOTE", "**ChatGPT:** Вот что я бы сделал:"))
    assert case.dropped()["l1"] == "owner_task_from_assistant"


def test_a_known_product_in_the_index_makes_an_assistants_turn_though_the_answer_names_no_product(tmp_path):
    """The live case: the answer made no ChatGPT item and no label names it, but the index knows it."""
    case = Case(tmp_path, "graph-quality/assistant-chat.md", known=[("K-0005", "product", "ChatGPT", ())])
    letter = "Тогда держи короткий шаблон письма выпускникам."
    case.add(task("t1", "держать короткий шаблон письма выпускникам", letter), link("l1", "assigned_to", "t1", "K-0000", letter))
    assert case.dropped() == {"l1": "owner_task_from_assistant", "t1": "task_without_doer"}


def test_the_tools_of_a_to_do_list_known_as_products_drop_no_owner_link(tmp_path):
    case = Case(tmp_path, "graph-quality/todo-by-tool.md",
                known=[("K-0005", "product", "Notion", ()), ("K-0006", "product", "Grok-бот", ()), ("K-0007", "product", "Бот курса", ())])
    rows = ["**Notion:** перенести заметки потока 4 в одну базу до пятницы.", "**Grok-бот:** поднять лимит запросов, иначе дайджест обрывается.",
            "**Бот курса:** добавить напоминание о домашке за день до занятия.", "[ ] Notion: открыть ассистенту доступ к базе"]
    for n, row in enumerate(rows):
        case.add(task(f"t{n}", f"task {n}", row), link(f"l{n}", "assigned_to", f"t{n}", "K-0000", row))
    checked = case.check()
    assert checked.drops == [] and checked.turns == 0         # no owner turn: no turns at all


# ---- A3 amendment (2): the header's typed mentions name an assistant; a person is never one ----------------------------------------

GQ1_OWN = "Завтра сам напишу трём выпускникам потока 4 про видеоотзывы."
GQ1_LETTER = "Тогда держи короткий шаблон письма выпускникам."


def gq1_case(tmp_path):
    """The live stand's answer: no product item, an index that knows only the owner, two Tasks assigned to the owner."""
    case = Case(tmp_path, "graph-quality/assistant-chat.md")
    case.add(task("t1", "написать трём выпускникам потока 4 про видеоотзывы", GQ1_OWN), link("l1", "assigned_to", "t1", "K-0000", GQ1_OWN),
             task("t2", "держать короткий шаблон письма выпускникам", GQ1_LETTER), link("l2", "assigned_to", "t2", "K-0000", GQ1_LETTER))
    return case


def test_ac2_i_a_product_mention_makes_the_assistants_turns_on_an_empty_index(tmp_path):
    case = gq1_case(tmp_path)
    checked = case.check(mentions=[("ChatGPT", "product"), ("Даурен", "person")])
    assert dict(checked.drops) == {"l2": "owner_task_from_assistant", "t2": "task_without_doer"} and checked.assistant_turns == 2


def test_ac2_ii_without_mentions_nothing_is_dropped_and_no_turn_is_an_assistants(tmp_path):
    checked = gq1_case(tmp_path).check(mentions=())
    assert checked.drops == [] and checked.assistant_turns == 0 and checked.turns == 4


def test_ac2_iii_a_mention_typed_by_a_subtype_of_product_counts(tmp_path):
    ext = tmp_path / "ext.toml"
    ext.write_text('format = "kos-graph.registry/1"\nversion = "0.2"\n[[object_type]]\nkey = "ai_assistant"\nname = "AI assistant"\n'
                   'parent = "product"\nsince = "0.2"\n')
    case = gq1_case(tmp_path)
    case.registry = registry.load_with_base([ext])
    checked = case.check(mentions=[("ChatGPT", "ai_assistant"), ("Даурен", "person")])
    assert dict(checked.drops) == {"l2": "owner_task_from_assistant", "t2": "task_without_doer"} and checked.assistant_turns == 2


def chat_case(tmp_path, lines, known=()):
    text = "\n".join(lines) + "\n"
    case = Case(tmp_path, TELEGRAM, known=known)
    case.eligible = EligibleText(text, [Segment(0, 0, text)], "x")
    return case


def test_ac2_iv_a_colleague_who_asks_the_owner_is_other_and_his_request_keeps_the_owners_link(tmp_path):
    ask = "Даурен, сделай выгрузку к пятнице"
    case = chat_case(tmp_path, [f"[2027-01-24 10:02] Ильяс: {ask}", "[2027-01-24 10:03] Даурен: Ок"])
    case.add(task("t1", "сделать выгрузку", ask), link("l1", "assigned_to", "t1", "K-0000", ask))
    checked = case.check(mentions=())
    assert checked.drops == [] and checked.assistant_turns == 0 and checked.turns == 2


@pytest.mark.parametrize("how", ["mention", "answer", "index", "none"])
def test_ac2_v_a_person_check_comes_before_the_product_check(tmp_path, how):
    ask = "Держи шаблон письма"
    known = [("K-0005", "product", "Алиса", ())] + ([("K-0006", "person", "Алиса Ким", ())] if how == "index" else [])
    case = chat_case(tmp_path, [f"[2027-01-24 10:02] Алиса: {ask}", "[2027-01-24 10:03] Даурен: Ок"], known=known)
    case.add(task("t1", "держать шаблон", ask), link("l1", "assigned_to", "t1", "K-0000", ask))
    if how == "answer":
        case.add(obj("p1", "person", "Алиса", ask))
    mentions = [("Алиса", "person")] if how == "mention" else []
    checked = case.check(mentions=mentions)
    if how == "none":                  # nothing names her a person: she is an assistant (kept as a test, so a change of it is seen)
        assert dict(checked.drops).get("l1") == "owner_task_from_assistant" and checked.assistant_turns == 1
    else:
        assert checked.drops == [] and checked.assistant_turns == 0


def test_ac2_vi_a_known_person_of_the_name_keeps_the_speaker_other(tmp_path):
    ask = "Держи шаблон письма"
    case = chat_case(tmp_path, [f"[2027-01-24 10:02] Claude: {ask}", "[2027-01-24 10:03] Даурен: Ок"],
                     known=[("K-0005", "product", "Claude", ()), ("K-0006", "person", "Claude Varnier", ())])
    case.add(task("t1", "держать шаблон", ask), link("l1", "assigned_to", "t1", "K-0000", ask))
    assert case.check().drops == [] and case.check().assistant_turns == 0


def test_ac2_vii_a_speaker_that_does_not_wholly_meet_the_product_is_other(tmp_path):
    ask = "Держи шаблон письма"
    case = chat_case(tmp_path, [f"[2027-01-24 10:02] Grok Ильяс: {ask}", "[2027-01-24 10:03] Даурен: Ок"])
    case.add(task("t1", "держать шаблон", ask), link("l1", "assigned_to", "t1", "K-0000", ask))
    checked = case.check(mentions=[("Grok", "product")])
    assert checked.drops == [] and checked.assistant_turns == 0


def test_ac2_viii_the_owner_stays_the_owner_though_a_product_mention_names_him(tmp_path):
    case = chat_case(tmp_path, ["[2027-01-24 10:02] Даурен: Привет", "[2027-01-24 10:03] Ильяс: Привет"])
    chat = taskcheck.turns(case.eligible, ["Даурен Альжанов", "Даурен"], taskcheck.assistant_forms([], case.registry, {}, None, [("Даурен", "product")]))
    assert [role for _, _, role in chat.lines] == ["owner", "other"]


def test_a_to_do_list_under_bold_product_labels_has_no_turns_and_no_owner_link_is_dropped(tmp_path):
    case = Case(tmp_path, "graph-quality/todo-by-tool.md")
    rows = ["**Notion:** перенести заметки потока 4 в одну базу до пятницы.", "**Grok-бот:** поднять лимит запросов, иначе дайджест обрывается.",
            "**Бот курса:** добавить напоминание о домашке за день до занятия.", "[ ] Notion: открыть ассистенту доступ к базе"]
    case.add(obj("a1", "product", "Notion", rows[0]), obj("a2", "product", "Grok-бот", rows[1]))
    for n, row in enumerate(rows):
        case.add(task(f"t{n}", f"task {n}", row), link(f"l{n}", "assigned_to", f"t{n}", "K-0000", row))
    checked = case.check()
    assert checked.drops == [] and checked.turns == 0


def test_the_turn_finder(tmp_path):
    owner = ["Даурен Альжанов", "Даурен"]
    assistants = [["ChatGPT"]]
    chat = taskcheck.turns(eligible_of("graph-quality/assistant-chat.md"), owner, assistants)
    assert [role for _, _, role in chat.lines][:3] == ["owner", "assistant", "owner"] and chat.has
    text = eligible_of("graph-quality/assistant-chat.md").text
    first_assistant = chat.lines[1][0]
    assert chat.at(first_assistant)[1] == "assistant" and chat.at(first_assistant - 1)[1] == "owner"
    assert chat.at(len(text.encode())) == (chat.lines[-1][1], chat.lines[-1][2]) and chat.at(-1) is None

    def found(text, owners=owner):
        return taskcheck.turns(EligibleText(text, [Segment(0, 0, text)], "x"), owners, assistants)

    assert not found("**Даурен:** привет\n\n**ChatGPT:** привет\n").lines == []
    five = "**Один Два Три Четыре Пять:** привет\n**Даурен:** да\n"
    assert found(five).lines == []                                                   # a speaker of five words is no turn line
    assert found("[ ] Notion: открыть доступ\n**Даурен:** да\n").lines == []         # a to-do box holds no digit; one speaker left
    assert found("**Даурен:** да\n\n**Даурен:** ещё да\n").lines == []               # one speaker only
    assert found("[10:02] Ерлан: привет\n[10:05] Мира: да\n").lines == []            # no owner line
    assert len(found("[10:02] Ерлан: привет\n[10:05] Даурен: да\n").lines) == 2
    assert len(found("Привет\n[10:02] Ерлан: привет\n[10:05] Даурен: да\n").lines) == 2 and found("**Даурен:** да\n[ ] Notion: x\n").lines == []


def test_a_turn_line_position_is_counted_in_bytes_of_the_segment_text():
    text = "Начало.\n**Даурен:** да\n**ChatGPT:** вот\n"
    both = EligibleText(text, [Segment(0, 100, text)], "x")
    lines = taskcheck.turns(both, ["Даурен"], [["ChatGPT"]]).lines
    assert [pos for pos, _, _ in lines] == [100 + len("Начало.\n".encode()), 100 + len("Начало.\n**Даурен:** да\n".encode())]


# ---- A3: no doer -------------------------------------------------------------------------------------------------------------------

def test_a_new_task_with_no_assigned_to_is_kept_with_its_links_values_and_dates_and_marked(tmp_path):
    case = Case(tmp_path, "graph-quality/deal-not-task.md", known=[("K-0004", "task", "прислать term sheet", ())])
    deal = "Ерлан Бекетов готов войти в раунд Qadam AI на $40 000, условия те же, что у остальных."
    case.add(task("t1", "войти в раунд", deal), obj("o2", "organization", "Qadam AI", "раунд Qadam AI"),
             link("l1", "about", "t1", "o2", deal), link("l2", "about", "o2", "t1", deal), value("v1", "t1", "due_date", "до пятницы", deal),
             {"id": "d1", "kind": "date", "about": "l1", "as_written": "29 января", "date_kind": "ends", "quote": deal},
             {"id": "d2", "kind": "date", "about": "v1", "as_written": "29 января", "date_kind": "ends", "quote": deal},
             {"id": "d3", "kind": "date", "about": "t1", "as_written": "29 января", "date_kind": "ends", "quote": deal},
             {"id": "d4", "kind": "date", "about": "o2", "as_written": "29 января", "date_kind": "ends", "quote": deal},
             task("t9", "known task", deal, match="K-0004"))
    checked = case.check()
    assert checked.drops == [] and checked.unnamed == ["t1"]                            # a known task is not asked for a doer
    assert taskcheck.apply(case.items, checked) == [] and [i["id"] for i in case.items if i.get("doer_not_named")] == ["t1"]
    assert taskcheck.counts(case.items) == {"task_without_doer": 0, "owner_task_from_assistant": 0, "dependents_dropped": 0}


def test_an_assistants_advice_with_no_doer_goes_with_its_links_values_and_dates(tmp_path):
    case = assistant_case(tmp_path)
    advice = "Попроси трёх выпускников потока 4 записать короткие видеоотзывы."
    case.add(task("t1", "записать видеоотзывы", advice), obj("o2", "organization", "Поток 4", "выпускников потока 4"),
             link("l1", "about", "t1", "o2", advice), link("l2", "about", "o2", "t1", advice), value("v1", "t1", "due_date", "до среды", advice),
             {"id": "d1", "kind": "date", "about": "l1", "as_written": "29 января", "date_kind": "ends", "quote": advice},
             {"id": "d2", "kind": "date", "about": "v1", "as_written": "29 января", "date_kind": "ends", "quote": advice},
             {"id": "d3", "kind": "date", "about": "t1", "as_written": "29 января", "date_kind": "ends", "quote": advice},
             {"id": "d4", "kind": "date", "about": "o2", "as_written": "29 января", "date_kind": "ends", "quote": advice})
    dropped = case.dropped()
    assert dropped == {k: "task_without_doer" for k in ("t1", "l1", "l2", "v1", "d1", "d2", "d3")}        # a date about another object stays
    marked = taskcheck.apply(case.items, case.check())
    assert {i["id"] for i in marked} == set(dropped) and all(i["dropped"] == "task_without_doer" for i in marked)
    assert taskcheck.counts(case.items) == {"task_without_doer": 1, "owner_task_from_assistant": 0, "dependents_dropped": 6}


def test_an_assigned_to_link_with_a_found_quote_to_a_meeting_is_not_a_doer(tmp_path):
    case = Case(tmp_path, "graph-quality/deal-not-task.md")
    sent = "Я пришлю Ерлану Бекетову term sheet до пятницы, 29 января."
    case.add(task("t1", "прислать term sheet", sent), link("l1", "assigned_to", "t1", "M-REC", sent))      # to a meeting: not a doer (amendment (3))
    assert case.dropped() == {"l1": "task_without_doer"} and case.check().unnamed == ["t1"]
    gone = Case(tmp_path / "x", "graph-quality/deal-not-task.md")
    gone.add(task("t1", "прислать term sheet", sent), link("l1", "assigned_to", "t1", "K-0000", "nowhere in the note"))
    assert gone.dropped() == {"l1": "task_without_doer"} and gone.check().unnamed == ["t1"]     # a link whose quote was not found is not counted as left


# ---- A3 amendment (3): only the owner, a person, an organisation or a proposed type can be a doer -------------------------------

def doer_case(tmp_path, target):
    """The live answer's shape (invented names) over an empty index: the owner's own Task, and the assistant's advice Task linked to `target`."""
    case = Case(tmp_path, "graph-quality/assistant-chat.md")
    letter = "Тогда держи короткий шаблон письма выпускникам."
    own = "Завтра сам напишу трём выпускникам потока 4 про видеоотзывы."
    case.add(target, task("t1", "написать трём выпускникам потока 4 про видеоотзывы", own), link("l1", "assigned_to", "t1", "K-0000", own),
             task("t2", "дать короткий шаблон письма выпускникам", letter), link("l2", "assigned_to", "t2", target["id"], letter))
    return case


def test_a_task_whose_only_link_is_to_the_assistant_as_a_product_is_dropped_with_that_link(tmp_path):
    case = doer_case(tmp_path, obj("chatgpt", "product", "ChatGPT", "**ChatGPT:** Вот что я бы сделал:"))
    assert case.dropped() == {"t2": "task_without_doer", "l2": "task_without_doer"}      # the owner's own Task is kept


@pytest.mark.parametrize("type_key, kept", [("organization", True), ("some_proposed_team", True), ("work", False), ("product", False)])
def test_a_link_counts_as_a_doer_by_the_type_of_its_target(tmp_path, type_key, kept):
    target = obj("x1", type_key, "Группа поддержки", "Тогда держи короткий шаблон письма выпускникам.")
    case = doer_case(tmp_path, target)
    assert (case.dropped().get("l2") is None) is kept


GROWN = ('format = "kos-graph.registry/1"\nversion = "0.2"\n'
         '[[object_type]]\nkey = "ngo"\nname = "NGO"\nparent = "organization"\nsince = "0.2"\n'
         '[[object_type]]\nkey = "contractor"\nname = "Contractor"\nparent = "person"\nsince = "0.2"\n'
         '[[object_type]]\nkey = "gadget"\nname = "Gadget"\nparent = "product"\nsince = "0.2"\n')


@pytest.mark.parametrize("type_key, kept", [("ngo", True), ("contractor", True), ("gadget", False)])
def test_a_type_grown_under_a_doer_type_is_a_doer(tmp_path, type_key, kept):
    ext = tmp_path / "ext.toml"
    ext.write_text(GROWN)
    case = doer_case(tmp_path, obj("x1", type_key, "выпускникам", "Тогда держи короткий шаблон письма выпускникам."))
    case.registry = registry.load_with_base([ext])
    assert (case.dropped().get("l2") is None) is kept


@pytest.mark.parametrize("parent, level, kept", [("person", "subtype", True), ("organization", "subtype", True), ("product", "subtype", False),
                                                  ("work", "subtype", False), ("thing", "root", True), ("nowhere", "subtype", True)])
def test_an_instance_of_a_proposed_type_is_judged_by_its_parent(tmp_path, parent, level, kept):
    quote = "Тогда держи короткий шаблон письма выпускникам."
    target = {**obj("x1", None, "Группа поддержки", quote), "instance": {"level": level, "proposal": "tp1"}}
    proposal = {"id": "tp1", "kind": "type_proposal", "parent": parent, "name": "Группа", "definition": "d", "quote": quote}
    case = doer_case(tmp_path, target)
    case.add(proposal)
    assert (case.dropped().get("l2") is None) is kept


@pytest.mark.parametrize("key, kept", [("s2.p1", True), ("s3.p1", False)])
def test_a_proposed_instance_finds_its_proposal_by_key_when_ids_repeat_across_stages(tmp_path, key, kept):
    quote = "Тогда держи короткий шаблон письма выпускникам."
    target = {**obj("x1", None, "Группа", quote), "instance": {"level": "subtype", "proposal": "p1", "proposal_key": key}}
    case = doer_case(tmp_path, target)
    case.add({"id": "p1", "key": "s2.p1", "kind": "type_proposal", "parent": "organization", "name": "Группа", "definition": "d", "quote": quote},
             {"id": "p1", "key": "s3.p1", "kind": "type_proposal", "parent": "product", "name": "Прибор", "definition": "d", "quote": quote})
    assert (case.dropped().get("l2") is None) is kept


def test_a_known_object_named_by_a_label_is_a_doer_only_when_a_person_or_an_organisation(tmp_path):
    for known, kept in ((("K-0005", "organization", "Кестрел", ()), True), (("K-0005", "product", "ChatGPT", ()), False)):
        case = Case(tmp_path / known[1], "graph-quality/assistant-chat.md", known=[known])
        letter = "Тогда держи короткий шаблон письма выпускникам."
        case.add(task("t2", "дать шаблон", letter), link("l2", "assigned_to", "t2", "K-0005", letter))
        assert (case.dropped().get("l2") is None) is kept


def test_an_item_already_dropped_is_not_checked_again(tmp_path):
    case = Case(tmp_path, "graph-quality/deal-not-task.md")
    sent = "Я пришлю Ерлану Бекетову term sheet до пятницы, 29 января."
    case.add(task("t1", "прислать term sheet", sent), {**link("l1", "assigned_to", "t1", "K-0000", sent), "dropped": "unknown_reference"})
    assert case.dropped() == {} and case.check().unnamed == ["t1"]
    assert taskcheck.apply(case.items, case.check()) == [] and case.items[1]["dropped"] == "unknown_reference"


def test_staged_items_are_read_by_their_keys(tmp_path):
    case = Case(tmp_path, "graph-quality/deal-not-task.md")
    sent = "Я пришлю Ерлану Бекетову term sheet до пятницы, 29 января."
    t1 = {**task("i1", "прислать term sheet", sent), "stage": "roots", "key": "roots:i1"}
    l1 = {**link("i1", "assigned_to", "i1", "K-0000", sent), "stage": "links", "key": "links:i1", "from_key": "roots:i1"}   # ids collide across stages
    case.items = [t1, l1]
    ranges = {"roots:i1": range_of(case.eligible, sent), "links:i1": range_of(case.eligible, sent)}
    result = taskcheck.check(case.items, ranges=ranges, registry=case.registry, labels=case.labels, index=case.index, eligible=case.eligible)
    assert result.drops == [] and result.tasks == 1
    case.items = [t1]
    result = taskcheck.check(case.items, ranges={"roots:i1": ranges["roots:i1"]}, registry=case.registry, labels=case.labels, index=case.index,
                             eligible=case.eligible)
    assert result.drops == [] and result.unnamed == ["roots:i1"]


# ---- AC-1, AC-2: the direct route, through a run ----------------------------------------------------------------------------------

@pytest.fixture
def direct(tmp_path, capsys, monkeypatch):
    """The direct route's stand (a checking run with no models file): `(lake, data, answers file, tmp)`."""
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake = cli_support.NoteLake()
    data = str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    return lake, data, "", tmp_path


def run_direct(direct, capsys, root_items, link_items):
    lake, data, _, tmp = direct
    r = write(tmp, "r.json", roots(*root_items))
    li = write(tmp, "l.json", links(*link_items))
    return cli_support.process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{r}",
                               "--answer-file", f"links:{li}", "--today", "2027-02-01")


def test_a_staged_run_keeps_a_task_without_a_doer_and_logs_it(direct, capsys):
    ledger = "The Client shall give the Supplier read-only access to the ledger by 1 March 2027."
    answer = [obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), obj("o2", "organization", "Brightwater Ltd", Q2),
              obj("t1", "task", "give read-only access to the ledger", ledger),
              obj("t2", "task", "answer in time", "The Supplier should answer within 15 days of receiving it.")]
    code, out, err = run_direct(direct, capsys, answer, [link("l1", "assigned_to", "t2", "o2", "The Supplier should answer within 15 days of receiving it."),
                                                      link("l2", "about", "t1", "o1", ledger), value("v1", "t1", "due_date", "1 March 2027", ledger)])
    assert code == 0 and last(out)["done"] == 1
    row = events(err, "TASKS_CHECKED")
    assert len(row) == 1
    assert (row[0]["tasks"], row[0]["task_without_doer"], row[0]["owner_task_from_assistant"],
            row[0]["dependents_dropped"], row[0]["turns"], row[0]["doer_not_named"]) == ("2", "0", "0", "0", "0", "1")
    assert events(err, "NOTE_RUN_FINISHED")[0]["tasks_dropped"] == "0"
    store = Store.open(direct[1], write=False)
    draft = json.loads(store.one("SELECT draft_json FROM draft_drafts ORDER BY rowid DESC LIMIT 1")["draft_json"])
    by_id = {i["id"]: i for i in draft["items"]}
    assert not any(i.get("dropped") for i in by_id.values()) and [k for k, i in by_id.items() if i.get("doer_not_named")] == ["t1"]
    assert "TASKS_CHECKED" in err and "give read-only access" not in err.split("TASKS_CHECKED", 1)[1].splitlines()[0]


def test_a_task_whose_only_doer_is_an_organisation_is_kept_and_its_link_is_out_of_range(direct, capsys):
    quote = "The Supplier should answer within 15 days of receiving it."
    code, out, err = run_direct(direct, capsys, [obj("o2", "organization", "Brightwater Ltd", Q2), obj("t2", "task", "answer in time", quote)],
                                [link("l1", "assigned_to", "t2", "o2", quote)])
    row = events(err, "TASKS_CHECKED")[0]
    assert (row["task_without_doer"], row["tasks"]) == ("0", "1")
    assert events(err, "LINKS_CHECKED")[0]["out_of_range"] == "1"
    draft = json.loads(Store.open(direct[1], write=False).one("SELECT draft_json FROM draft_drafts ORDER BY rowid DESC LIMIT 1")["draft_json"])
    task_item = next(i for i in draft["items"] if i["id"] == "t2")
    assert not task_item.get("dropped") and events(err, "NOTE_RUN_FINISHED")[0]["tasks_dropped"] == "0"


def test_a_link_to_a_person_whose_quotes_do_not_name_him_is_kept_with_its_task(direct, capsys):
    quote = "The Supplier should answer within 15 days of receiving it."
    code, out, err = run_direct(direct, capsys, [obj("p1", "person", "Wen Okafor", "By Wen Okafor"), obj("t2", "task", "answer in time", quote)],
                                [link("l1", "assigned_to", "t2", "p1", quote)])
    row = events(err, "TASKS_CHECKED")[0]
    assert (row["task_without_doer"], row["dependents_dropped"]) == ("0", "0")      # SPEC-326: kept; the evidence marks `doer_not_named`
    assert events(err, "NOTE_RUN_FINISHED")[0]["tasks_dropped"] == "0"


# ---- AC-1: the Harness route -------------------------------------------------------------------------------------------------------

def test_the_harness_check_keeps_a_task_without_a_doer_and_the_next_review_is_told(stand, capsys, tmp_path):
    lake, data, tmp = stand
    ledger = "The Client shall give the Supplier read-only access to the ledger by 1 March 2027."
    quick = "The Supplier should answer within 15 days of receiving it."
    first = items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), obj("o2", "organization", "Brightwater Ltd", Q2),
                  obj("t1", "task", "give read-only access to the ledger", ledger), obj("t2", "task", "answer in time", quick),
                  link("l1", "assigned_to", "t2", "o2", quick), link("l2", "about", "t1", "o1", ledger),
                  value("v1", "t1", "due_date", "1 March 2027", ledger))
    bundles = tmp / "b"
    code, out, err = process(lake, data, capsys, tmp, {1: first, 2: items(changed=False)}, "--bundle-dir", str(bundles))
    assert code == 0 and last(out)["done"] == 1
    folder = next(bundles.iterdir()) / "extract" / "2"
    rows = json.loads((folder / "REMARKS.json").read_text())
    assert [(r["item"], r["reason"], r["kept"]) for r in rows] == [("t1", "task_without_doer", True)]
    previous = {i["id"] for i in json.loads((folder / "PREVIOUS.json").read_text())["items"]}
    assert previous == {"o1", "o2", "t1", "t2", "l1", "l2", "v1"}
    assert [(e["reason"], e["kept"]) for e in events(err, "HARNESS_ITEM_REMARK")] == [("task_without_doer", "1")]
    checked = events(err, "HARNESS_PASS_CHECKED")[0]
    assert checked["dropped"] == "0"
    row = events(err, "TASKS_CHECKED")
    assert len(row) == 1 and (row[0]["tasks"], row[0]["task_without_doer"], row[0]["dependents_dropped"], row[0]["doer_not_named"]) == ("2", "0", "0", "1")
    assert events(err, "NOTE_RUN_FINISHED")[0]["tasks_dropped"] == "0"
    draft = json.loads(Store.open(data, write=False).one("SELECT draft_json FROM draft_drafts ORDER BY rowid DESC LIMIT 1")["draft_json"])
    by_id = {i["id"]: i for i in draft["items"]}
    assert not any(i.get("dropped") for i in by_id.values()) and by_id["t1"]["doer_not_named"] is True
    assert not (set(by_id) - {"o1", "o2", "t1", "t2", "l1", "l2", "v1"})


def test_a_review_that_writes_the_task_again_with_a_doer_keeps_it(stand, capsys):
    lake, data, tmp = stand
    ledger = "The Client shall give the Supplier read-only access to the ledger by 1 March 2027."
    first = items(obj("o2", "organization", "Brightwater Ltd", Q2), obj("t1", "task", "give read-only access to the ledger", ledger))
    second = items(obj("o2", "organization", "Brightwater Ltd", Q2), obj("t1", "task", "give read-only access to the ledger", ledger),
                   link("l1", "assigned_to", "t1", "o2", ledger), changed=True)
    code, out, err = process(lake, data, capsys, tmp, {1: first, 2: second, 3: items(changed=False)})
    assert code == 0 and decided(err)["published"] == "2"
    assert [e["reason"] for e in events(err, "HARNESS_ITEM_REMARK")] == ["task_without_doer"]
    assert (events(err, "TASKS_CHECKED")[0]["task_without_doer"], events(err, "TASKS_CHECKED")[0]["doer_not_named"]) == ("0", "0")


def decided(err):
    return events(err, "HARNESS_PASSES_DECIDED")[-1]


# ---- F2: a large note's kept first review ends the passes ----------------------------------------------------------------------

def reviewed(*extra, changed=True):
    return items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), *extra, changed=changed)


def test_pass_3_does_not_start_over_the_bound_when_pass_2_is_kept_with_few_dropping_remarks(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    monkeypatch.setattr(route_mod, "REVIEW_TWO_MAX_CHARS", 10)
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: reviewed(), 3: items(changed=False)})
    row = decided(err)
    assert (row["passes"], row["published"], row["reason"]) == ("2", "2", "review_two") and last(out)["done"] == 1
    assert len(events(err, "HARNESS_PASS_STARTED")) == 2


def test_five_dropping_remarks_still_skip_pass_3_and_six_do_not(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    monkeypatch.setattr(route_mod, "REVIEW_TWO_MAX_CHARS", 10)
    nowhere = [obj(f"x{n}", "organization", f"Nowhere {n} Ltd", "this is not in the note") for n in range(6)]
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: reviewed(*nowhere[:5]), 3: items(changed=False)})
    assert decided(err)["reason"] == "review_two" and decided(err)["passes"] == "2"
    kept_true = events(err, "HARNESS_ITEM_REMARK")
    assert sum(1 for e in kept_true if e["kept"] == "0") == 5
    lake2, data2, tmp2 = stand
    code, out, err = process(lake2, data2, capsys, tmp, {1: good(), 2: reviewed(*nowhere), 3: items(changed=False)}, "--again")
    assert decided(err)["passes"] == "3" and decided(err)["reason"] == "unchanged"


def test_a_remark_that_keeps_its_item_does_not_count(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    monkeypatch.setattr(route_mod, "REVIEW_TWO_MAX_CHARS", 10)
    slips = [obj(f"m{n}", "organization", f"Match {n} Ltd", QUOTE, match="K-9999") for n in range(8)]
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: reviewed(*slips), 3: items(changed=False)})
    assert decided(err)["reason"] == "review_two" and sum(1 for e in events(err, "HARNESS_ITEM_REMARK") if e["kept"] == "1") == 8


def test_under_the_bound_pass_3_starts_and_an_unchanged_pass_2_ends_as_before(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: reviewed(), 3: items(changed=False)})
    assert decided(err)["passes"] == "3" and decided(err)["reason"] == "unchanged"
    monkeypatch.setattr(route_mod, "REVIEW_TWO_MAX_CHARS", 10)
    lake2, data2, tmp2 = stand
    code, out, err = process(lake2, data2, capsys, tmp, {1: good(), 2: items(changed=False)}, "--again")
    assert (decided(err)["passes"], decided(err)["reason"]) == ("2", "unchanged")


def test_a_failed_pass_2_does_not_skip_pass_3(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    monkeypatch.setattr(route_mod, "REVIEW_TWO_MAX_CHARS", 10)
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 3: items(changed=False)})
    assert [e["outcome"] for e in events(err, "HARNESS_PASS_ENDED")] == ["described", "no_output", "unchanged"]
    assert decided(err)["reason"] == "unchanged"


def test_a_draft_second_pass_after_a_failed_first_pass_does_not_skip_the_first_review(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    monkeypatch.setattr(route_mod, "REVIEW_TWO_MAX_CHARS", 10)
    code, out, err = process(lake, data, capsys, tmp, {2: good(), 3: items(changed=False)})
    assert [e["outcome"] for e in events(err, "HARNESS_PASS_ENDED")] == ["no_output", "described", "unchanged"]
    assert decided(err)["passes"] == "3" and decided(err)["reason"] == "unchanged"


def test_an_item_with_an_unfound_quote_has_one_remarks_row_beside_the_row_of_the_task_check(stand, capsys, tmp_path):
    lake, data, tmp = stand
    ledger = "The Client shall give the Supplier read-only access to the ledger by 1 March 2027."
    first = items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), obj("t1", "task", "give read-only access to the ledger", ledger),
                  link("l1", "about", "t1", "o1", "this is not in the note"))
    bundles = tmp / "b"
    code, out, err = process(lake, data, capsys, tmp, {1: first, 2: items(changed=False)}, "--bundle-dir", str(bundles))
    rows = json.loads((next(bundles.iterdir()) / "extract" / "2" / "REMARKS.json").read_text())
    assert sorted((r["item"], r["reason"]) for r in rows) == [("l1", "quote_not_found"), ("t1", "task_without_doer")]


def test_the_harness_check_drops_only_a_tasks_link_to_a_product(stand, capsys, tmp_path):
    lake, data, tmp = stand
    quick = "The Supplier should answer within 15 days of receiving it."
    first = items(obj("o2", "product", "Brightwater Suite", Q2), obj("t2", "task", "answer in time", quick), link("l1", "assigned_to", "t2", "o2", quick))
    bundles = tmp / "b"
    code, out, err = process(lake, data, capsys, tmp, {1: first, 2: items(changed=False)}, "--bundle-dir", str(bundles))
    assert code == 0
    rows = json.loads((next(bundles.iterdir()) / "extract" / "2" / "REMARKS.json").read_text())
    assert sorted((r["item"], r["reason"], r["kept"]) for r in rows) == [("l1", "task_without_doer", False), ("t2", "task_without_doer", True)]


def test_the_direct_route_drops_only_a_tasks_link_to_a_product(direct, capsys):
    quote = "The Supplier should answer within 15 days of receiving it."
    code, out, err = run_direct(direct, capsys, [obj("o9", "product", "Brightwater Suite", "By Wen Okafor"), obj("t2", "task", "answer in time", quote)],
                                [link("l1", "assigned_to", "t2", "o9", quote)])
    row = events(err, "TASKS_CHECKED")[0]
    assert (row["task_without_doer"], row["dependents_dropped"], row["doer_not_named"]) == ("0", "1", "1")
