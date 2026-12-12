"""SPEC-096 part 3 and part 10: the prompts (fixed text, the verbatim paragraphs of `prompt.py`), the digests, and the pure parts of the check."""

import re

import pytest

from kos_graph.extraction import prompt as prompt_mod
from kos_graph.harness import passes, pins


def test_the_prompts_hold_no_cyrillic_except_the_pronoun_in_a_quoted_form():
    for backfill in (False, True):
        for review in (False, True):
            text = passes.template(review=review, backfill=backfill)
            for sentence in (passes.TASK_NAME_SENTENCE, passes.DEADLINE_SENTENCE):    # SPEC-069 amendment 37's examples, word for word
                text = text.replace(sentence, "")
            letters = set(re.findall(r"[Ѐ-ӿ]", text))
            assert letters <= {"я"}, (backfill, review, letters)


def test_the_verbatim_paragraphs_are_cut_from_the_direct_prompts_with_only_the_two_named_replacements():
    roots = prompt_mod.ROOTS_PROMPT
    names = passes._paragraph(roots, "Names. ")
    assert names in roots and names == passes.NAMES
    subject = passes._paragraph(roots, "The note's subject. ")
    assert subject in roots and passes.SUBJECT != subject                        # the two replacements are made
    for text in (passes.template(review=False, backfill=False), passes.template(review=True, backfill=False)):
        assert passes.NAMES in text and passes.SUBJECT in text
    back = passes.template(review=False, backfill=True)
    assert passes.BACKFILL_TYPES in back and passes.BACKFILL_MATCH in back and passes.BACKFILL_TYPES not in passes.template(review=False, backfill=False)


def test_the_four_templates_differ_and_the_digest_follows_each_of_them_and_the_runtime_pin(monkeypatch):
    digests = passes.template_digests()
    assert len(digests) == 4 and len(set(digests)) == 4
    before = passes.passes_digest()
    monkeypatch.setattr(pins, "INPUT_LAYOUT", "harness-passes-9")
    assert passes.passes_digest() != before
    monkeypatch.setattr(pins, "INPUT_LAYOUT", "harness-passes-3")
    monkeypatch.setattr(pins, "PACKAGE_PIN", "@deepseek-ai/dsh@9.9.9")
    assert passes.passes_digest() != before
    monkeypatch.setattr(pins, "PACKAGE_PIN", "@deepseek-ai/dsh@" + pins.PACKAGE_VERSION)
    assert passes.passes_digest() == before


def test_the_fingerprint_names_the_accepted_runtime_not_the_image_that_runs(monkeypatch):
    # SPEC-096 amendment (i): a rebuild with the same content moves IMAGE only, so no note is read again.
    before = passes.passes_digest()
    monkeypatch.setattr(pins, "IMAGE", "sha256:" + "0" * 64)
    assert passes.passes_digest() == before
    monkeypatch.setattr(pins, "ACCEPTED_RUNTIME_IMAGE", "sha256:" + "1" * 64)
    assert passes.passes_digest() != before


def test_the_review_prompt_names_the_two_review_files_and_every_remark_code_and_the_draft_prompt_does_not():
    review, draft = passes.template(review=True, backfill=False), passes.template(review=False, backfill=False)
    for code in ("not_an_object", "unknown_kind", "field_missing", "field_unknown", "field_type", "id_invalid", "id_repeated", "level_invalid",
                 "quote_too_long", "over_limit", "unknown_type", "unknown_class", "unknown_member", "unknown_reference", "quote_not_found"):
        assert code in review and code not in draft, code
    assert "PREVIOUS.json" in review and "REMARKS.json" in review and "PREVIOUS.json" not in draft


def test_the_rendered_prompt_fills_the_numbers_and_leaves_no_placeholder():
    text = passes.render(review=False, backfill=False, chars=1234, runs=[0], known_rows=5, known_cut=0, header_cut=0)
    assert "1,234 characters" in text and not re.findall(r"\{[A-Z_]+\}", text)


def test_a_change_of_a_verbatim_paragraph_in_the_direct_prompt_changes_the_digest_of_the_passes(monkeypatch):
    before = passes.passes_digest()
    monkeypatch.setattr(passes, "NAMES", passes.NAMES + " Changed.")
    assert passes.passes_digest() != before
