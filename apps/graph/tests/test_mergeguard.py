"""SPEC-069 amendment 28: the merge guard's predicate (`stands`, `refuses`) on invented forms and quotes."""

import pytest

from kos_graph.extraction import mergeguard
from kos_graph.extraction.mergeguard import MERGE_ENDING, refuses, stands


def test_the_ending_tolerance_is_two():
    assert MERGE_ENDING == 2


def test_equal_words_stand_and_the_match_is_case_punctuation_and_yo_insensitive():
    assert stands("Алия", "Веду вместе с Алия.")
    assert stands("Атлас Логистик", "Перевели склад в «атлас-логистик».")      # punctuation is a word break
    assert stands("Артём", "артем пришёл")                                       # ё as е


def test_an_empty_form_and_an_empty_quote_never_stand():
    for ending in (0, 2):
        assert not stands("", "Алия пришла", ending)
        assert not stands("   ", "Алия пришла", ending)
        assert not stands("«»", "Алия пришла", ending)         # a form with no word
        assert not stands("Алия", "", ending)
        assert not stands("Алия", "…!", ending)                # a quote with no word
        assert not stands("", "", ending)


def test_an_inflected_word_stands_by_the_ending_tolerance_and_only_there():
    assert stands("Динара", "Веду вместе с Динарой Сапаровой.")                # `дина` kept, `динарой` is 1 longer
    assert not stands("Динара", "Веду вместе с Динарой Сапаровой.", 0)         # the literal reading
    assert stands("Арман", "Дай Арману знать")
    assert stands("Кайрат", "Скажи Кайрату")
    assert not stands("Арман", "Дай Арманчику знать")                          # 4 characters longer than the form word


def test_the_quote_word_may_be_at_most_ending_characters_longer_and_must_begin_with_the_kept_part():
    assert stands("Динара", "динаре")                       # same length, shares `дина`
    assert not stands("Динара", "динаромания")              # too long (11 > 8)
    assert not stands("Динара", "дианой")                   # does not begin with `дина`


def test_a_word_of_three_characters_or_fewer_is_kept_whole():
    assert stands("Дан", "Дан пришёл")
    assert not stands("Дан", "Данияр пришёл")               # `дан` kept whole, `данияр` is 3 longer
    assert stands("Дан", "Дана пришла")                     # 1 longer: within the bound
    assert not stands("Дан", "Дон пришёл")
    assert not stands("Ли", "Лидия пришла")                 # kept whole, 3 longer
    assert stands("Ли", "Лии пришла")


def test_at_least_three_characters_are_kept():
    assert stands("Анна", "Анне сказали")                    # four characters: `анн` kept
    assert not stands("Анна", "Аня сказала")                # `анн` is not the start of `аня`
    assert stands("Марат", "Мараты были")                   # `мара` kept (5 - 2 = 3, three kept: `мар`)
    assert stands("Марат", "Мария пришла")                  # the known limit: `мар` kept and the word is 1 longer than the form
    assert not stands("Марат", "Мария Ивановна и Маргарита приехали, а Марк нет", 0)


def test_a_form_word_with_a_digit_is_never_tolerant():
    assert stands("Модель М1", "новая Модель М1 вышла")
    assert not stands("GPT5", "GPT5x вышел")                # `gpt5` has a digit: equal or nothing
    assert not stands("Версия 2024", "Версия 2024го вышла")
    assert stands("Версия 2024", "Версия 2024 вышла")
    assert not stands("Арабика ٣٤٥", "Арабика ٣٤٥٦٧ готова")   # Unicode Nd (Arabic-indic digits) counts as a digit
    assert stands("Арабика", "Арабику любят")


def test_consecutive_words_of_a_multi_word_form_stand_in_order_only():
    assert stands("Ерлан Сатпаев", "Ерлан Сатпаев сказал")
    assert stands("Ерлан Сатпаев", "Ерлана Сатпаева ждут")                      # both words inflected
    assert stands("Ерлан Сатпаев", "Ерлан: Сатпаев сказал и ушёл")              # punctuation is a word break: still consecutive
    assert not stands("Ерлан Сатпаев", "Ерлан сказал, что Сатпаев ушёл")        # not consecutive
    assert not stands("Ерлан Сатпаев", "Сатпаев Ерлан")                         # not in order
    assert not stands("Ерлан Сатпаев", "Ерлан")                                 # the form is longer than the quote
    assert stands("Атлас Логистик", "в Атласе Логистике")


def test_a_longer_form_is_not_made_to_stand_by_one_of_its_words():
    assert not stands("Grok-бот дайджеста рынка", "Grok: у этого ноутбука нет вентилятора")
    assert not stands("Grok-бот дайджеста рынка", "Grok: держи его на подставке.")
    assert stands("Grok-бот дайджеста рынка", "Grok-бот дайджеста рынка опять молчит с утра.")


def test_with_the_ending_zero_the_words_must_be_equal():
    assert not stands("Динара", "Динарой", 0)
    assert stands("Динара", "Динара", 0)
    assert not mergeguard.refuses("Динара Сапарова", "Веду вместе с Динарой Сапаровой.", ["Динара"], 2)
    assert mergeguard.refuses("Динара Сапарова", "Веду вместе с Динарой Сапаровой.", ["Динара"], 0)


def test_refuses_is_false_when_the_name_has_a_key_of_a_form():
    assert not refuses("Kamila Nurlanova", "q", ["Камила Нурланова"])          # the Latin key (spec exemption (a))
    assert not refuses("камила  нурланова", "q", ["Камила Нурланова"])         # the normalised key
    assert not refuses("Тимур", "Он обещал.", ["Тимур Ахметов", "Тимур"])     # an alias
    assert refuses("Камила", "q", ["Камила Нурланова"])                         # one word of a longer name: no key, no quote


def test_an_empty_name_key_is_no_key():
    assert refuses("", "q", ["", "Камила"])
    assert refuses("…", "q", ["…", "Камила"])
    assert refuses("   ", "", [""])


def test_refuses_is_true_when_nothing_stands_and_false_when_a_form_does():
    forms = ["Grok-бот дайджеста рынка"]
    assert refuses("Grok", "**Grok:** У ноутбука нет вентилятора", forms)
    assert not refuses("Grok", "Grok-бот дайджеста рынка сломался", forms)
    assert refuses("Динара Сапарова", "Веду вместе с Динарой Сапаровой", ["Динара"], 0) is True
    assert not refuses("Динара Сапарова", "Веду вместе с Динарой Сапаровой", ["Динара"])
    assert refuses("anything", "Алия", [])                                      # no forms: nothing stands
    assert refuses("Парафраз", "", ["Задача"])                                  # an empty quote


@pytest.mark.parametrize("form,quote,ending,expected", [
    ("Алия", "Веду вместе с Алией Нурлановой", 2, True),
    ("Алия", "Веду вместе с Алией Нурлановой", 0, False),
    ("Арман", "Арману отправили", 2, True),
    ("Кайрат", "Кайрату отправили", 2, True),
    ("Кайрат", "Кайратом", 2, True),
    ("Кайрат", "Кайратовна", 2, False),
])
def test_persons_in_an_inflected_quote(form, quote, ending, expected):
    assert stands(form, quote, ending) is expected
