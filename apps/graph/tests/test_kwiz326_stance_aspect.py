"""SPEC-326 A2 (stance and aspect, one derived modality) and A3 (compact output, absent means default). Invented text only."""

import json
import re

import pytest

from extraction_support import link, obj, value
from kos_graph.extraction import draft as draft_mod, prompt as prompt_mod
from kos_graph.harness import inputs, passes
from test_second_look import Stand


def facts(run):
    return {f["relation"]: f for f in run.draft["claimEvidence"]["facts"]}


def assign(tmp_path, **extra):
    text = "Berik will print the badges."
    items = [obj("p", "person", "Berik Aman", text), obj("t", "task", "Print the badges", text),
             link("a", "assigned_to", "t", "p", text, doer_text="Berik", **extra)]
    return facts(Stand(tmp_path).run(1, text, items))["assigned_to"]["evidence"]


@pytest.mark.parametrize("given,derived", [
    ({"modality": "decided", "aspect": "planned"}, "planned"),          # no stance that beats the aspect: the aspect
    ({"modality": "asserted", "aspect": "completed"}, "completed"),
    ({"modality": "negated", "aspect": "planned"}, "negated"),          # these stances beat the aspect
    ({"modality": "proposed", "aspect": "planned"}, "proposed"),
    ({"modality": "reported", "aspect": "completed"}, "reported"),
    ({"modality": "hypothesis", "aspect": "planned"}, "hypothesis"),
    ({"modality": "conditional", "aspect": "planned"}, "conditional"),
    ({"modality": "uncertain", "aspect": "completed"}, "uncertain"),
    ({"modality": "decided"}, "decided"), ({"aspect": "planned"}, "planned"), ({}, "asserted")])
def test_the_evidence_modality_is_derived_by_precedence_and_keeps_stance_and_aspect(tmp_path, given, derived):
    evidence = assign(tmp_path, **given)
    assert evidence["modality"] == derived
    assert evidence.get("aspect") == given.get("aspect") and evidence["stance"] == given.get("modality", "asserted")


def test_a_decided_assignment_with_an_aspect_stays_a_decision_while_its_modality_reads_planned(tmp_path):
    evidence = assign(tmp_path, modality="decided", aspect="planned")
    assert evidence["kind"] == "decision" and evidence["modality"] == "planned"


def test_an_old_style_planned_or_completed_modality_is_read_as_that_aspect_with_the_stance_asserted():
    item = {"kind": "link", "modality": "planned"}
    draft_mod.clean_extras(item)
    assert item["modality"] == "asserted" and item["aspect"] == "planned" and draft_mod.derived_modality(item) == "planned"
    item = {"kind": "link", "modality": "completed", "aspect": "planned"}
    draft_mod.clean_extras(item)
    assert item["aspect"] == "planned"                                    # a given aspect is kept


def test_a_value_outside_its_set_is_dropped_and_not_defaulted_and_an_absent_one_reads_as_asserted():
    bad = {"kind": "value", "modality": "maybe", "aspect": "soon"}
    draft_mod.clean_extras(bad)
    assert "modality" not in bad and "aspect" not in bad
    absent = {"kind": "date"}
    draft_mod.clean_extras(absent)
    assert absent["modality"] == "asserted" and "speaker" not in absent and "reading" not in absent


def test_a_decided_move_is_applied_by_its_stance_whatever_the_aspect(tmp_path):
    text = "Deadline moved from 10 May 2029 to 20 May 2029."
    items = [obj("t", "task", "Send the invoice", text), obj("o", "person", "Берик Нурланов", text, match="K-0000"),
             link("a", "assigned_to", "t", "o", text),
             value("v1", "t", "due_date", "10 May 2029", text),
             value("v2", "t", "due_date", "20 May 2029", text, modality="decided", aspect="planned", change="moved",
                   previous_as_written="10 May 2029")]
    stand = Stand(tmp_path)
    run = stand.run(1, text, items, note_date="2029-05-01")
    rows = {r["value"]: r["time_kind"] for r in stand.env.store.q("SELECT value, time_kind FROM asrt_assertions WHERE relation_key='due_date'")}
    assert rows == {"2029-05-10": "starts_and_ends", "2029-05-20": "starts"}
    new = next(f for f in run.draft["claimEvidence"]["facts"] if "moved_from" in f["evidence"])
    assert new["evidence"]["modality"] == "planned" and new["evidence"]["stance"] == "decided"


def test_the_schema_lines_list_only_the_required_fields_and_the_prompt_defines_every_stance_and_aspect():
    optional = ("modality", "aspect", "speaker", "doer_text", "context_quote", "reading", "change", "previous_as_written")
    braces = [re.search(r"\{[^}]*\}", line).group(0) for line in (passes.LINK_LINE, passes.DATE_LINE, passes.BACKFILL_DATE_LINE, passes.VALUE_LINE)]
    braces += re.findall(r"- `(?:link|date|value)`: (\{[^}]*\})", prompt_mod.PROMPT)
    assert len(braces) == 7 and not [b for b in braces if any(f'"{name}"' in b for name in optional)]
    sentence = prompt_mod.MODALITY_SENTENCE
    for word in (*draft_mod.STANCES, *draft_mod.ASPECTS):
        assert word in sentence
    assert "never write one as null or empty" in sentence and "only when" in prompt_mod.LINK_EXTRA and "only when" in prompt_mod.DATE_EXTRA


def test_previous_json_is_written_in_the_compact_form():
    item = {"id": "l", "kind": "link", "type": "assigned_to", "from": "t", "to": "p", "quote": "q", "modality": "asserted", "speaker": None,
            "doer_text": "Berik", "context_quote": "", "aspect": "planned"}
    written = json.loads(inputs.previous_file([item]))["items"][0]
    assert written == {"id": "l", "kind": "link", "type": "assigned_to", "from": "t", "to": "p", "quote": "q", "doer_text": "Berik",
                       "aspect": "planned"}
    assert json.loads(inputs.previous_file([{**item, "modality": "decided"}]))["items"][0]["modality"] == "decided"


def test_an_explicit_null_modality_defaults_to_asserted_but_an_unknown_one_is_dropped():
    item = {"kind": "link", "modality": None, "aspect": None}
    draft_mod.clean_extras(item)
    assert item["modality"] == "asserted" and "aspect" not in item
    unknown = {"kind": "link", "modality": "maybe"}
    draft_mod.clean_extras(unknown)
    assert "modality" not in unknown


@pytest.mark.parametrize("backfill", [False, True])
def test_a_harness_prompt_defines_the_optional_fields_and_the_date_reading_once(backfill):
    text = passes.template(review=False, backfill=backfill)
    assert text.count("`modality`, only when it is not asserted") == 1 and text.count("Give `reading` only when") == 1
