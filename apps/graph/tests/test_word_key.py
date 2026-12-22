"""SPEC-326 B1: the word key and the prefix match. Invented words only."""

import pytest

from kos_graph.extraction.normalize import prefix_match, word_key


def matches(a, b):
    ka, kb = word_key(a), word_key(b)
    return ka == kb or prefix_match(ka, kb)


@pytest.mark.parametrize("a,b", [("Мария", "Марина"), ("Иван", "Иванов"), ("Данияр", "Данимир"), ("Алма", "Алматы"),
                                 ("Иван", "Иваном"), ("Ana", "Analyst")])
def test_must_not_match(a, b):
    assert not matches(a, b)


@pytest.mark.parametrize("a,b", [("Кварцит", "Кварците"), ("Бекзат", "Бекзаттың"), ("Ғалымжан", "Ғалымжанмен"),
                                 ("Самат", "Самата"), ("Кварцит", "кварцит")])
def test_must_match(a, b):
    assert matches(a, b)


def test_key_removes_combining_marks_and_folds_case():
    assert word_key("E\u0301CLAIR") == word_key("éclair") == "eclair"


def test_limits_are_configurable():
    ka, kb = word_key("Иван"), word_key("Иванов")
    assert not prefix_match(ka, kb)
    assert prefix_match(ka, kb, long_tail_at_min=2)
    assert not prefix_match(word_key("Кварцит"), word_key("Кварците"), minimum=8)


def test_digits_are_not_a_shared_start():
    assert not prefix_match("1234", "12345")


def test_an_alias_counts_only_as_a_whole_word_of_the_note():
    from kos_graph.extraction.normalize import alias_in_note
    text = "зарин отправил счёт. mira signed."
    assert alias_in_note("Зарин", text) and alias_in_note("mira", text)
    assert not alias_in_note("ари", text) and not alias_in_note("Mir", text) and not alias_in_note("", text)
