"""SPEC-069 amendment 29 (AC-21, unit and run level): names from the note's own words, the note's subject, the Task and Meeting
definitions, `grounded`, the cause `name_ungrounded` and the loop rule `repeats`. Invented data only."""

import hashlib
import json

import pytest

from kos_graph import log
from kos_graph.extraction import (EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION, batch as batch_mod, draft as draft_mod, matching,
                                  mergeguard, model as model_mod, prompt as prompt_mod, repeats, run as run_mod, secondlook,
                                  stage_blocks)
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.normalize import normalise
from kos_graph.extraction.registry_view import DEFINITIONS, ModelView
from kos_graph.inbox import fill as fill_mod, fillpolicy
from kos_graph.inbox.memindex import MemIndex
from kos_graph.store import Store

from extraction_support import StubReader, answer, link, make_note, obj, params, registry_base
from helpers import Env
from staged_support import hand_off, links, roots, staged_note

# ---- versions, digests, prompt text, definitions -------------------------------------------------------------------------------

# re-pinned with SPEC-069 amendments 37 (task names, deadlines) and 38 (`given`), on the same rise
SINGLE_DIGEST = "1883d5a1d1d4343ee9b4882dfbf8e7c001f1d404db33c73d490bf5657a1f2421"
STAGED_DIGESTS = {"roots": "8b03b6ad033ebd7647b05126ad000abdc38a0404214e57c3fd62f096848d95b2",
                  "subtypes": "e6bc7bbf786ef1a45fe44b5a49d007ee8a6edd6cb5913aa80a82828382ab96b6",
                  "links": "e4e20f09450dbdce0bab4106646ed1ecb27a5b807f70d684aedaa717275ed492"}
OBJECT_LINE = ('- `object`: {"id","kind":"object","type","name","aliases":[...],"match","quote"}. `name` and `aliases` as below.'
               ' For a person, give "given": the word of the name that is the given (first) name, whatever the word order.')   # amendment 38
NAMES = ("Names. `name` is the name the note gives the object, in the note's own words, the fullest one when it gives several. "
         "A task is named by its action, in the note's own language and words, as an infinitive or a verbal noun (\"показать "
         "архитектуру Hermes\", \"send the venue contract to Mira\"), without its doer and without the words of the promise or request; "
         "the doer is given only as an assigned_to link. "     # amendment 37
         "When the passage names the object only by a common word that would fit any object of its kind, build the name from the words "
         "of the note that tell which one, its title and headings included: a note titled \"Acme — memo\" that speaks of \"the deal\" "
         "gives the name \"Acme deal\". A word may be put in its dictionary form; add no word the note does not hold. `aliases` are other "
         "names of this same object that the note writes: never the name of another object, and never a common word alone.")
SUBJECT = ("The note's subject. When the note's title (the `Title` hint above, usually also the note's first heading) names a thing the "
           "note is about, that thing is an object of this note: give it once, named as the title names it without the words that only "
           "say what kind of note this is, and quote the heading or another passage of the note text that names it. When that thing is "
           "the meeting this note records (M-REC below), its item is that meeting's, with `\"match\": \"M-REC\"`, not a second object. "
           "A note titled \"Acme website — journal\" gives the object \"Acme website\". A title that names only the kind of note or a "
           "date gives no object.")
# Task's line as SPEC-069 amendment 35 narrows it: a definite doer, and no call of a text to all its readers (amendment 29's text before)
TASK = ("One action that a definite doer from the world of the notes promised, offered, was asked or agreed to do, perhaps with a due "
        "date: the doer, or the one asked, is a person, team or organisation the note names or identifies, or the owner of the notes, "
        "and a to-do that the owner of the notes sets counts as promised. It is a task whether still open or already done, when the "
        "note says it was promised, offered, asked or agreed; an action only reported as done is not a task. A call, a piece of advice "
        "or an exhortation that a text addresses to all its readers or to anyone in general is not a task, nor is a rule or a practice "
        "it recommends, nor an instruction between figures of a story, a scripture or an example that the text retells or quotes: they "
        "are not from the world of the notes. It is an object of its own beside any thing it concerns.")
MEETING = ("A dated gathering of people, past or planned, also one the note names only in passing: a meeting, a call, a lesson or class "
           "session, a dinner.")


def test_versions_and_the_pinned_digests():
    assert (EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION) == (("2.14", "3.14"))
    assert prompt_mod.digest() == SINGLE_DIGEST
    assert prompt_mod.staged_digests() == STAGED_DIGESTS
    assert secondlook.VERSION_FLOOR == {2: (2, 5), 3: (3, 5)}        # the gate's floor stays


def test_the_two_prompts_hold_the_object_line_and_the_two_paragraphs_in_their_places():
    for text, tasks in ((prompt_mod.PROMPT, prompt_mod.TASKS), (prompt_mod.ROOTS_PROMPT, prompt_mod.TASKS_WHAT)):     # SPEC-103: the Tasks paragraph between
        assert text.count(OBJECT_LINE) == 1 and text.count(NAMES + " " + prompt_mod.ALIAS_SENTENCE + "\n\n" + tasks + "\n\n" + SUBJECT + "\n\n") == 1
    after = prompt_mod.PROMPT.split(SUBJECT + "\n\n")[1]
    assert after.startswith("If the note records a meeting")
    before = prompt_mod.PROMPT.split(NAMES)[0]
    assert before.endswith("or its name as the note writes it.\n\n")      # SPEC-326: the modality paragraph ends the paragraphs before Names
    roots_after = prompt_mod.ROOTS_PROMPT.split(SUBJECT + "\n\n")[1]
    assert roots_after.startswith("Links, dates and values are asked for in a later step; do not give them now.")
    assert prompt_mod.ROOTS_PROMPT.split(NAMES)[0].endswith('"definition","quote"}.\n\n')
    # the other prompts do not change
    assert "`name` as written in the note" in prompt_mod.BACKFILL_PROMPT
    assert NAMES not in prompt_mod.BACKFILL_PROMPT and NAMES not in prompt_mod.SUBTYPES_PROMPT


def test_the_definitions_are_exactly_the_specified_text():
    assert DEFINITIONS["task"] == TASK and DEFINITIONS["meeting"] == MEETING


def test_the_rendered_registry_blocks_are_pinned_with_the_versions():
    reg = registry_base()
    view = ModelView(reg)
    single = view.render()
    assert f"- Task [under Work]: {TASK}" in single and f"- Meeting [under Work]: {MEETING}" in single
    roots_block = stage_blocks.roots_registry(view)
    assert f"- Task: {TASK}" in roots_block and f"- Meeting: {MEETING}" in roots_block
    # a change of the definitions changes these digests, and with them the extractor versions must rise
    assert hashlib.sha256(single.encode()).hexdigest() == PINNED_SINGLE_BLOCK
    assert hashlib.sha256(roots_block.encode()).hexdigest() == PINNED_ROOTS_BLOCK


# re-pinned with SPEC-069 amendment 35's Task line and SPEC-074 Amendment 5's Product line (one rise for both: 2.11 and 3.11)
# and again with SPEC-069 amendment 37's Product line (no written work), on the same rise
PINNED_SINGLE_BLOCK = "03d3762770a145f845f6f8d514e82c89d12ab3fc51439123fbfe76998c1e2166"
PINNED_ROOTS_BLOCK = "64a69c0cea2f9d612f16af5508b84a727592b69c2ae9450ba86574e110acdfbe"

# ---- grounded and refuses ----------------------------------------------------------------------------------------------------


def test_grounded_by_the_word_rule_in_any_order_and_place():
    text = "Смотрю сделку с Тулпар по лизингу с середины августа."
    assert mergeguard.grounded("Сделка Тулпар по лизингу", text)            # an ending
    assert mergeguard.grounded("лизинг Тулпар", text)                        # another order
    assert not mergeguard.grounded("Сделка Береке", text)                     # a missing word
    assert not mergeguard.grounded("", text) and not mergeguard.grounded("  ", text)
    assert not mergeguard.grounded("Сделка", "")


def test_grounded_short_words_digits_and_another_script():
    assert mergeguard.grounded("мой", "мойка")                              # a short word is kept whole, up to 2 letters longer
    assert not mergeguard.grounded("мой", "мойкаа")
    assert mergeguard.grounded("mb-2", "поставить ИБП для mb-2") and not mergeguard.grounded("mb-2", "mb-22")   # a digit: equal
    assert not mergeguard.grounded("Erlan Satbaev", "Ерлан Сатбаев")        # no Latin key: another script is not grounded


def test_refuses_with_and_without_text():
    forms = ["Сделка Тулпар по лизингу"]
    quote = "Сделку по лизингу закрыли в пятницу."
    name = "Сделка Тулпар по лизингу"
    assert mergeguard.refuses(name, quote, forms, text=None) is False        # revision 1
    assert mergeguard.refuses(name, quote, forms) is False
    assert mergeguard.refuses(name, quote, forms, text=quote) is True        # a name the note does not hold: the quote test decides
    assert mergeguard.refuses(name, quote, forms, text="Сделку с Тулпар по лизингу закрыли в пятницу.") is False
    assert mergeguard.refuses(name, "Сделка Тулпар по лизингу закрыта.", forms, text=quote) is False   # the quote names the form


def test_stands_does_not_depend_on_the_items_name_and_refuses_differs_only_by_exemption_a():
    forms, quote = ["Сделка Тулпар по лизингу"], "Сделку по лизингу закрыли в пятницу."
    for name in ("Сделка Тулпар по лизингу", "сделка тулпар по лизингу", "Совсем другое", ""):
        assert mergeguard.stands(forms[0], quote) is False
        assert mergeguard.refuses(name, quote, forms, text="Сделку по лизингу") is True
    # with a name that is grounded and has the key, exemption (a) holds as before
    assert mergeguard.refuses("Сделка Тулпар по лизингу", quote, forms, text="Сделка Тулпар по лизингу") is False


# ---- repeats.find ------------------------------------------------------------------------------------------------------------


def ri(ident, name, lo, hi, type_="task", match="new", **more):
    return {"id": ident, "kind": "object", "type": type_, "name": name, "aliases": [], "match": match, "quote": "q",
            "quote_found": True, "byte_range": [lo, hi], **more}


LOOP = [ri("t1", "перенести станок с первого склада на второй", 0, 60), ri("t2", "поставить новый фильтр на вытяжку", 61, 100),
        ri("t3", "заказать лампы для цеха", 101, 130),
        ri("p1", "Сауле", 131, 190, "person"), ri("p2", "Ержан", 131, 190, "person"), ri("p3", "Бахыт", 131, 190, "person"),
        ri("f1", "фильтр", 61, 100, "product"),
        ri("r1", "перенести станок", 0, 40), ri("r2", "поставить новый фильтр", 61, 90), ri("r3", "заказать лампы", 101, 125),
        ri("r4", "перенесли", 0, 30), ri("r5", "поставили", 61, 80), ri("r6", "заказать", 101, 115)]


def test_the_loop_is_found_with_each_repeat_pointing_at_the_first_task_of_its_sentence():
    found = repeats.find(LOOP)
    assert found == {"r1": "t1", "r2": "t2", "r3": "t3", "r4": "t1", "r5": "t2", "r6": "t3"}


def test_a_chain_points_at_the_kept_item_and_the_threshold_is_three():
    chain = [ri("a", "перенести станок с первого склада", 0, 50), ri("b", "перенести станок", 0, 30), ri("c", "перенести", 0, 20)]
    assert repeats.find(chain) == {}                                           # two repeats: none
    assert repeats.find(chain + [ri("d", "станок", 0, 10)]) == {"b": "a", "c": "a", "d": "a"}      # three: all, C -> A
    assert repeats.find(chain, threshold=2) == {"b": "a", "c": "a"}


def test_the_compound_name_shape_and_other_types_matches_and_ranges_are_no_repeats():
    items = [ri("g1", "Grok-бот курса", 0, 40, "product"), ri("g2", "Grok", 5, 20, "product"),
             ri("t1", "проверить бэкап сервера", 41, 90), ri("b1", "бэкап", 60, 80, "product"),
             ri("t2", "проверить", 60, 75, match="K-0001"), ri("t3", "проверить бэкап", 91, 120)]
    assert repeats.find(items, threshold=1) == {"g2": "g1"}                   # only the name standing in the name; the rest are not
    assert repeats.find(items) == {}


def test_reserved_types_the_recorded_meeting_a_missing_quote_and_dropped_items_are_left_out():
    base = [ri("a", "перенести станок с первого склада", 0, 50)]
    more = [ri("b", "перенести станок", 0, 30), ri("c", "перенести", 0, 20), ri("d", "станок", 0, 10)]
    assert len(repeats.find(base + more)) == 3
    assert repeats.find(base + [{**more[0], "match": "M-REC"}, more[1], more[2]]) == {}
    assert repeats.find(base + [{**more[0], "type": "content"}, more[1], more[2]]) == {}
    assert repeats.find(base + [{**more[0], "reserved": True}, more[1], more[2]]) == {}
    assert repeats.find(base + [{**more[0], "quote_found": False}, more[1], more[2]]) == {}
    assert repeats.find(base + [{**more[0], "dropped": "x"}, more[1], more[2]]) == {}
    other_kind = [{**more[0], "kind": "link"}, more[1], more[2]]
    assert repeats.find(base + other_kind) == {}


def test_instances_of_different_proposals_are_not_repeats_of_each_other():
    a = {**ri("a", "перенести станок с первого склада", 0, 50, None), "instance": {"level": "root", "proposal": "x"}}
    bs = [{**ri(n, nm, 0, 30, None), "instance": {"level": "root", "proposal": p}} for n, nm, p in
          (("b", "перенести станок", "y"), ("c", "перенести", "y"), ("d", "станок", "y"))]
    assert repeats.find([a, *bs]) == {}
    same = [{**b, "instance": {"level": "root", "proposal": "x"}} for b in bs]
    assert len(repeats.find([a, *same])) == 3


# ---- decide: names not in the note exempt no pick ----------------------------------------------------------------------------


@pytest.fixture
def index(tmp_path):
    s = Store.open(tmp_path / "d")
    ix = ObjectIndex(s)
    yield ix
    s.close()


def add(index, type_key, name, aliases=(), **more):
    return index.add_object(type_key, name, aliases, run="r0", **more)


def item(ident, type_, name, quote, match="new", aliases=()):
    return {**obj(ident, type_, name, quote, match=match, aliases=aliases), "quote_found": True}


def block_of(index, *mentions):
    return matching.build_candidates(index, list(mentions), normalise(" ".join(m[0] for m in mentions)), None)


def label_of(block, known):
    return next(k for k, v in block.labels.items() if v == known.object_id)


D1 = "Тулпар — мемо"
DEAL = "Сделка Тулпар по лизингу"
D2_TEXT = "# Береке — мемо\n\nСделку по лизингу закрыли в пятницу."
D2_QUOTE = "Сделку по лизингу закрыли в пятницу."
D2B_TEXT = "# Береке — мемо\n\nСделку с Тулпар по лизингу закрыли в пятницу."
D2B_QUOTE = "Сделку с Тулпар по лизингу закрыли в пятницу."


def deal_case(index, text, quote, **kw):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    known = add(index, "project", DEAL)
    block = block_of(index, (DEAL, "project"))
    label = label_of(block, known)
    refusals, causes = [], {}
    out = matching.decide([item("a", "project", DEAL, quote, match=label)], block, index, has_meeting=False,
                          registry=registry_base(), refusals=refusals, causes=causes, text=text, **kw)
    return known, out["a"], refusals, causes


def test_iii_a_copied_name_the_note_does_not_hold_exempts_no_pick_and_the_pair_goes_to_the_second_look(index):
    known, d, refusals, causes = deal_case(index, D2_TEXT, D2_QUOTE)
    assert (d.decision, d.layer, d.pairs, d.merge_refused, d.cause) == ("unsure", "none", [known.object_id], known.object_id, "merge_unquoted")
    assert d.key_ungrounded and refusals == [("a", known.object_id)] and causes == {("a", known.object_id): "merge_unquoted"}
    counted = matching.counts({"a": d}, [])
    assert counted["merges_unquoted"] == 1 and counted["merges_hint_only"] == 0 and counted["key_ungrounded"] == 1


def test_iii_b_a_name_whose_words_are_in_the_note_is_exempt_by_key_as_before(index):
    known, d, refusals, _ = deal_case(index, D2B_TEXT, D2B_QUOTE)
    assert (d.decision, d.layer, d.object_id, d.merge_refused) == ("enriched", "model", known.object_id, None)
    assert not d.key_ungrounded and refusals == []


def test_without_text_the_decision_is_revision_fours(index):
    known, d, refusals, _ = deal_case(index, None, D2_QUOTE)
    assert (d.decision, d.layer, d.object_id) == ("enriched", "model", known.object_id) and refusals == [] and not d.key_ungrounded


def test_a_rule_hit_on_a_known_object_is_hint_only_for_an_ungrounded_name_and_asks_when_no_pick_was_taken(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    known = add(index, "project", DEAL)
    block = block_of(index)
    refusals, causes = [], {}
    d = matching.decide([item("a", "project", DEAL, D2_QUOTE)], block, index, has_meeting=False, registry=registry_base(),
                        refusals=refusals, causes=causes, text=D2_QUOTE)["a"]
    assert (d.decision, d.layer, d.pairs, d.merge_refused, d.cause) == ("unsure", "none", [known.object_id], known.object_id,
                                                                         "name_ungrounded")
    assert refusals == [("a", known.object_id)] and causes == {("a", known.object_id): "name_ungrounded"} and d.key_ungrounded
    counted = matching.counts({"a": d}, [])
    assert counted["merges_unquoted"] == 1 and counted["merges_hint_only"] == 0
    # confirmed by the second look with a found quote: enriched by the second look, cause kept
    d2 = matching.decide([item("a", "project", DEAL, D2_QUOTE)], block, index, has_meeting=False, registry=registry_base(),
                         confirmed={("a", known.object_id)}, text=D2_QUOTE)["a"]
    assert (d2.decision, d2.layer, d2.object_id, d2.restored, d2.cause) == ("enriched", "second_look", known.object_id,
                                                                            known.object_id, "name_ungrounded")
    # grounded: the rule enriches as before
    d3 = matching.decide([item("a", "project", DEAL, D2B_QUOTE)], block, index, has_meeting=False, registry=registry_base(),
                         text=D2B_TEXT)["a"]
    assert (d3.decision, d3.layer, d3.object_id) == ("enriched", "rule", known.object_id)


def test_a_rule_hit_on_the_owner_admitted_by_name_is_not_withdrawn(index):
    owner = add(index, "person", "Берик Нурланов", ["я", "Берик"], owner=True)
    block = block_of(index)
    d = matching.decide([item("a", "person", "Берик Нурланов", "q")], block, index, has_meeting=False, registry=registry_base(),
                        text="Совсем другой текст")["a"]
    assert (d.decision, d.layer, d.object_id) == ("enriched", "rule", owner.object_id) and not d.key_ungrounded


def test_a_hit_on_an_object_this_run_made_is_unchanged(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    block = block_of(index)
    out = matching.decide([item("a", "task", "заказать лампы", "q"), item("b", "task", "заказать лампы", "q")], block, index,
                          has_meeting=False, registry=registry_base(), text="Заказать лампы для цеха")
    assert out["a"].decision == "new" and (out["b"].decision, out["b"].layer, out["b"].object_id) == ("enriched", "rule", out["a"].object_id)


def test_the_fills_policy_grounds_too_and_a_run_without_text_is_revision_fours(tmp_path):
    s = Store.open(tmp_path / "f")
    ix = ObjectIndex(s)
    with s.tx():
        ix.add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
        ix.add_object("project", DEAL, [], run="r0", object_id="d1")
    mem = MemIndex(s, registry_base())
    out = fillpolicy.decide([{**item("a", "project", DEAL, D2_QUOTE), "key": "a"}], mem, text=D2_QUOTE)
    d = out.decisions["a"]
    assert (d.decision, d.cause, d.pairs, d.merge_refused) == ("unsure", "name_ungrounded", ["d1"], "d1")
    assert out.merges_unquoted == 1 and out.merges_hint_only == 0 and out.key_ungrounded == 1 and ("a", "d1") in out.refusals
    mem = MemIndex(s, registry_base())
    out2 = fillpolicy.decide([{**item("a", "project", DEAL, D2_QUOTE), "key": "a"}], mem, text=None)
    assert (out2.decisions["a"].decision, out2.decisions["a"].layer, out2.key_ungrounded) == ("enriched", "rule", 0)
    mem = MemIndex(s, registry_base())
    out3 = fillpolicy.decide([{**item("a", "project", DEAL, D2B_QUOTE), "key": "a"}], mem, text=D2B_TEXT)
    assert (out3.decisions["a"].decision, out3.decisions["a"].layer) == ("enriched", "rule")
    s.close()


# ---- the run: a loop, end to end -----------------------------------------------------------------------------------------------

L1 = ("Журнал мастерской. Перенесли станок с первого склада на второй. Поставили новый фильтр на вытяжку. "
      "Отдельно отправить логистику Сауле, Ержану и Бахыту. Заказать лампы для цеха до пятницы.")
S1 = "Перенесли станок с первого склада на второй."
S2 = "Поставили новый фильтр на вытяжку."
S3 = "Отдельно отправить логистику Сауле, Ержану и Бахыту."
S4 = "Заказать лампы для цеха до пятницы."


def loop_items():
    return [obj("o1", "task", "перенести станок с первого склада на второй", S1),
            obj("o2", "task", "поставить новый фильтр на вытяжку", S2),
            obj("o3", "task", "заказать лампы для цеха", S4),
            obj("o4", "person", "Сауле", S3), obj("o5", "person", "Ержан", S3), obj("o6", "person", "Бахыт", S3),
            obj("o7", "product", "фильтр", S2),
            obj("o8", "task", "перенести станок", "Перенесли станок с первого склада"),
            obj("o9", "task", "поставить новый фильтр", "Поставили новый фильтр"),
            obj("o10", "task", "заказать лампы", "Заказать лампы для цеха"),
            obj("o11", "task", "перенесли", "Перенесли станок"),
            obj("o12", "task", "поставили", "Поставили новый фильтр"),
            obj("o13", "task", "заказать", "Заказать лампы")]


LINKS = [link("l1", "assigned_to", "o11", "K-0000", S1), link("l2", "about", "o9", "o7", S2),
         *[link(f"d{n}", "assigned_to", f"o{n}", "K-0000", S1) for n in (1, 2, 3, 8, 9, 10, 12, 13)]]      # SPEC-103: a Task has a doer


def start(tmp_path, capsys, staged, *, duties=False):
    env = Env(tmp_path, level=4)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    reader = StubReader()
    statements = [f"Берик Нурланов должен {item['name']}." for item in loop_items()[:3]]
    proposed = LINKS
    if duties:
        # Keep the original looping roots and references. Each link now
        # cites its own explicit assignment to the actual owner.
        proposed = [{**link, "quote": statements[i]} if i is not None else link
                    for link, i in zip(LINKS, [0, None, 0, 1, 2, 0, 1, 2, 1, 2], strict=True)]
    raw = make_note(reader, "l1", L1 + (" " + " ".join(statements) if duties else ""), doc_type="note")
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    capsys.readouterr()
    if staged:
        p, outcome = staged_note(env, reader, raw, "sha256:" + "5" * 64,
                                 {"roots": roots(*loop_items()), "links": links(*proposed)})
    else:
        p = params(env.store, model_mod.InjectedSource([answer(*loop_items(), *proposed)]), reader)
        outcome = run_mod.process_note(p, content_id="sha256:" + "5" * 64, note=raw, epoch=1, file="F",
                                       modified_at="2026-11-03T12:00:00.000Z")
    return env, p, outcome


@pytest.mark.parametrize("staged", [True, False])
def test_the_loop_collapses_to_its_kept_items_and_nothing_is_written_for_a_repeat(tmp_path, capsys, staged):
    env, p, outcome = start(tmp_path, capsys, staged, duties=True)
    err = capsys.readouterr().err
    items = {i["id"]: i for i in outcome.draft["items"] if i["kind"] == "object"}
    names = ("o8", "o9", "o10", "o11", "o12", "o13")
    first = {"o8": "o1", "o9": "o2", "o10": "o3", "o11": "o1", "o12": "o2", "o13": "o3"}
    for n in names:
        it = items[n]
        assert it["decision"] == "repeat" and it["repeat_of"] == items[first[n]]["key" if staged else "id"]
        assert it["object_id"] == items[first[n]]["object_id"] and "merge_refused" not in it and "second_look" not in it
    assert sorted(i["type"] for i in items.values() if i["decision"] == "new") == ["person"] * 3 + ["product"] + ["task"] * 3
    assert outcome.counts["created"] == 7 and outcome.counts["repeats"] == 6
    assert "ANSWER_REPEATS" in err and "items=13 repeats=6 kept=3" in err and ("stage=roots" if staged else "stage=single") in err
    assert "repeats=6" in err.split("MATCHES_DECIDED")[1].split("\n")[0] and "repeats=6 key_ungrounded=0" in err.split("MATCHES_DECIDED")[1]
    for name in ("перенесли", "поставили", "Сауле"):
        assert name not in err
    # no index row holds a repeat's name
    rows = [r["form"] for r in env.store.q("SELECT form FROM idx_keys")]
    assert "перенесли" not in rows and "перенести станок" not in rows and "перенести станок с первого склада на второй" in rows
    # the links of a repeat resolve to the kept item: the assignment's subject is the first task
    result = hand_off(env, p, outcome) if staged else env.enter([outcome.batch], run=outcome.run)
    claims = outcome.batch["claims"]
    task = next(o for o in outcome.batch["objects"] if o.get("name") == "перенести станок с первого склада на второй")
    names_of_kept = {"перенести станок с первого склада на второй", "поставить новый фильтр на вытяжку", "заказать лампы для цеха"}
    assigned = [c for c in claims if c["relation"] == "assigned_to"]
    kept_refs = {o["ref"] for o in outcome.batch["objects"] if o.get("name") in names_of_kept}      # SPEC-103: every task has its doer link now
    assert {c["subject"]["ref"] for c in assigned} == kept_refs and {"ref": task["ref"]} in [c["subject"] for c in assigned]
    about = [c for c in claims if c["relation"] == "about"]
    assert len(about) == 1 and about[0]["subject"] != about[0]["object"]
    # the export gives each repeat the kept item's object and the layer `repeat`
    export = draft_mod.export_v1(outcome.draft)
    by = {i["id"]: i for i in export["items"] if i["kind"] == "object"}
    for n in names:
        assert by[n]["merged_by"] == "repeat" and by[n]["resolved_to"] == by[first[n]]["resolved_to"]


@pytest.mark.parametrize("staged", [True, False])
def test_the_original_log_has_no_unmarked_individual_assignments(tmp_path, capsys, staged):
    env, p, outcome = start(tmp_path, capsys, staged)
    assert outcome.counts["repeats"] == 6
    # SPEC-326: nothing is withheld for a doer the quote does not name; such a link is kept and carries the mark
    facts = [f for f in outcome.draft["claimEvidence"]["facts"] if f["relation"] == "assigned_to"]
    assert facts and all(f["evidence"]["marks"] or f["evidence"].get("actor") for f in facts)
    hand_off(env, p, outcome)


def test_the_loop_in_a_looping_answer_leaves_a_second_look_no_repeat_passage(tmp_path, capsys):
    env, p, outcome = start(tmp_path, capsys, False)
    for it in outcome.draft["items"]:
        if it["kind"] == "object" and it["decision"] == "repeat":
            assert not secondlook._decided_by_code({"decision": it["decision"], "layer": it["layer"], "extractor_version": "2.9"})


def test_a_self_link_makes_no_claim_and_is_counted(tmp_path, capsys):
    env = Env(tmp_path, level=4)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    reader = StubReader()
    raw = make_note(reader, "l2", L1, doc_type="note")
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    capsys.readouterr()
    items = [*loop_items(), *LINKS[2:], link("l3", "about", "o9", "o2", S2)]            # a link from a repeat to its own kept item
    p = params(env.store, model_mod.InjectedSource([answer(*items)]), reader)
    outcome = run_mod.process_note(p, content_id="sha256:" + "6" * 64, note=raw, epoch=1, file="F", modified_at="2026-11-03T12:00:00.000Z")
    err = capsys.readouterr().err
    assert not [c for c in outcome.batch["claims"] if c["relation"] == "about"]
    assert "links_self=1" in err.split("BATCH_BUILT")[1]
    assert any(i["id"] == "l3" for i in outcome.draft["items"])


def test_under_the_threshold_nothing_is_a_repeat(tmp_path, capsys):
    env = Env(tmp_path, level=4)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    reader = StubReader()
    raw = make_note(reader, "l3", "Grok-бот курса работает на Grok. Ербол обещал проверить бэкап сервера.", doc_type="note")
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    capsys.readouterr()
    items = [obj("a", "product", "Grok-бот курса", "Grok-бот курса работает на Grok."), obj("b", "product", "Grok", "работает на Grok"),
             obj("c", "task", "проверить бэкап сервера", "Ербол обещал проверить бэкап сервера."),
             obj("d", "product", "бэкап", "проверить бэкап сервера"), obj("e", "task", "проверить", "проверить бэкап")]
    p = params(env.store, model_mod.InjectedSource([answer(*items)]), reader)
    outcome = run_mod.process_note(p, content_id="sha256:" + "7" * 64, note=raw, epoch=1, file="F", modified_at="2026-11-03T12:00:00.000Z")
    err = capsys.readouterr().err
    assert outcome.counts["repeats"] == 0 and "ANSWER_REPEATS" not in err
    assert all(i.get("decision") != "repeat" for i in outcome.draft["items"])


def test_the_single_run_request_holds_the_new_text_and_the_registry_lines(tmp_path, capsys):
    env, p, outcome = start(tmp_path, capsys, False)
    call = env.store.one("SELECT request_body FROM draft_calls WHERE run=?", (outcome.run,))
    body = call["request_body"] if call else None
    blocks = {r["block"]: r["text"] for r in env.store.q("SELECT block, text FROM draft_blocks WHERE run=?", (outcome.run,))}
    assert f"- Task [under Work]: {TASK}" in blocks["registry"] and f"- Meeting [under Work]: {MEETING}" in blocks["registry"]
    assert body is None or (OBJECT_LINE in body and NAMES in body and SUBJECT in body)


# ---- the fill skips a repeat -------------------------------------------------------------------------------------------------


def test_the_fills_endpoint_of_a_repeat_is_its_kept_item_and_the_eligible_text_is_read_from_the_stored_block(tmp_path):
    class Stub:
        def one(self, sql, args):
            return {"text": "Заказать лампы"} if args == ("r1",) else None
    s = Stub()
    assert fill_mod.eligible_text(s, "r1") == "Заказать лампы" and fill_mod.eligible_text(s, "r2") is None
    mem = type("M", (), {"type_of": staticmethod(lambda o: "task")})()
    kept = {"key": "roots.o1", "kind": "object", "type": "task", "quote_found": True, "decision": "new", "object_id": "obj1"}
    rep = {"key": "roots.o2", "kind": "object", "type": "task", "quote_found": True, "decision": "repeat", "repeat_of": "roots.o1",
           "object_id": "obj1"}
    draft = {"given": {"labels": {}, "recorded_meeting": None}}
    ctx = (draft, {"roots.o1": kept, "roots.o2": rep}, {}, {}, set(), type("M2", (), {"objs": {"obj1": 1}, "retypes": {}})(), None, {})   # SPEC-104 B11.3: no held candidates
    assert fill_mod._endpoint("o2", "roots.o2", ctx) == fill_mod._endpoint("o1", "roots.o1", ctx) == {
        "tok": "roots.o1", "type": "task", "label": ("roots.o1", "obj1")}


# ---- AC-21 (iii) end to end: the second look is asked and the counts show it ---------------------------------------------------


def two_deals(tmp_path, capsys, second_text, second_quote):
    env = Env(tmp_path, level=4)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    reader = StubReader()
    first = "Смотрю сделку с Тулпар по лизингу с середины августа."
    raw1 = make_note(reader, "d1", f"# Тулпар — мемо\n\n{first}", doc_type="note", title="Тулпар — мемо")
    raw2 = make_note(reader, "d2", f"# Береке — мемо\n\n{second_text}", doc_type="note", title="Береке — мемо")
    p1 = params(env.store, model_mod.InjectedSource([answer(obj("a", "project", DEAL, first))]), reader)
    out1 = run_mod.process_note(p1, content_id="sha256:" + "8" * 64, note=raw1, epoch=1, file="F1", modified_at="2026-11-03T12:00:00.000Z")
    run_mod.complete_handoff(p1, out1, env.enter([out1.batch], run=out1.run))
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    capsys.readouterr()
    p2 = params(env.store, model_mod.InjectedSource([answer(obj("a", "project", DEAL, second_quote, match="K-0001"))]), reader)
    out2 = run_mod.process_note(p2, content_id="sha256:" + "9" * 64, note=raw2, epoch=1, file="F2", modified_at="2026-11-04T12:00:00.000Z")
    return out1, out2, capsys.readouterr().err


def test_iii_end_to_end_the_copied_name_goes_to_the_second_look(tmp_path, capsys):
    out1, out2, err = two_deals(tmp_path, capsys, D2_QUOTE, D2_QUOTE)
    cands = json.loads(json.dumps(out2.draft["given"]["labels"]))
    assert out1.draft["items"][0]["object_id"] in cands.values()
    item = out2.draft["items"][0]
    assert item["decision"] == "unsure" and item["merge_refused"] == {"object_id": out1.draft["items"][0]["object_id"],
                                                                      "reason": "merge_unquoted"}
    assert item["second_look"]["outcome"] == "refused" and item["second_look"]["reason"] == "no_answer"
    assert len(item["pairs"]) == 1
    assert out2.counts["key_ungrounded"] == 1 and out2.counts["merges_unquoted"] == 1
    assert "key_ungrounded=1" in err and "SECOND_LOOK_ASKED" in err and "pairs=1" in err.split("SECOND_LOOK_ASKED")[1]
    assert DEAL not in err and D2_QUOTE not in err


def test_iii_b_end_to_end_a_name_the_note_holds_is_exempt_by_key(tmp_path, capsys):
    out1, out2, err = two_deals(tmp_path, capsys, D2B_QUOTE, D2B_QUOTE)
    item = out2.draft["items"][0]
    assert (item["decision"], item["layer"], item["object_id"]) == ("enriched", "model", out1.draft["items"][0]["object_id"])
    assert out2.counts["key_ungrounded"] == 0 and out2.counts["merges_unquoted"] == 0 and "merge_refused" not in item
