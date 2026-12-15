"""SPEC-106, Part 3 on the graph side: the seeds (AC-9), the candidates and the block's lines (AC-10), the quote's forms for a
table in a note (AC-5's join), the split of the read (AC-8) and the selection by code. Every name and quote is invented."""

from __future__ import annotations

import re

import pytest

from graph_fixture import read_all
from kos_search import graph as graph_module
from kos_search.graph import GraphReader, Seeds, select_by_code, unit_form
from kos_search.store import Index
from spec106_world import REQUEST, passages_of_note, world

OP = "00000000-0000-0000-0000-0000000000f1"


@pytest.fixture
def index(tmp_path):
    made = Index(tmp_path / "idx").open()
    yield made
    made.close()


def read(w, query, passages=(), transcripts=False, **more):
    return read_all(w.reader, OP, query, list(passages), w.index, {**REQUEST, **more}, transcripts)


def relations(out):
    return sorted({fact["relation"] for fact in out.facts})


# -- AC-9: the seeds -------------------------------------------------------------------------------------------------------------


def owner_world(tmp_path, index):
    objects = [("Dauren Alzhanov", "person", {"owner": True}), ("Timur Bekov", "person", {"aliases": ["Timur"]}),
               ("parser task", "task"), ("pilot team", "organization"), ("weekly sync", "meeting"), ("pilot rollout", "project")]
    assertions = [
        dict(kind="link", subject="parser task", relation="assigned_to", target="Dauren Alzhanov", quote="Dauren Alzhanov owns the parser task"),
        dict(kind="link", subject="Dauren Alzhanov", relation="member_of", target="pilot team", quote="Dauren Alzhanov belongs to the pilot team"),
        dict(kind="link", subject="Dauren Alzhanov", relation="participant_of", target="weekly sync", quote="Dauren Alzhanov attends the weekly sync"),
        dict(kind="link", subject="Timur Bekov", relation="assigned_to", target="pilot rollout", quote="Timur Bekov runs the pilot rollout"),
        dict(kind="value", subject="Dauren Alzhanov", relation="role", value="lead", quote="Dauren Alzhanov is the lead"),
    ]
    return world(tmp_path, index, objects, assertions)


def test_named_seeds_and_the_owner_only_for_the_relations_the_questions_words_name(tmp_path, index):
    w = owner_world(tmp_path, index)
    timur = read(w, "Какие задачи у Тимура?")
    assert timur.counters["seeds_named"] == 1 and timur.owner_seed is False and relations(timur) == ["assigned_to"]
    assert [f["subject"]["name"] for f in timur.facts] == ["Timur Bekov"]
    mine = read(w, "Какие у меня задачи?")
    assert mine.owner_seed is True and mine.counters["seeds_named"] == 0 and relations(mine) == ["assigned_to"]
    team = read(w, "Who is on our team?")
    assert team.owner_seed is True and relations(team) == ["member_of"]
    for question in ("What did I write about the pilot?", "Я еду в командировку, что взять?", "What should I do eventually?"):
        out = read(w, question)
        assert out.owner_seed is False and (out.state, out.reason) == ("none_found", "no_seeds"), question
    # a first-person word and the owner's own name: a named seed with every relation
    named = read(w, "Show me everything about Dauren Alzhanov and my tasks")
    assert named.owner_seed is True and named.counters["seeds_named"] == 1
    assert relations(named) == ["assigned_to", "member_of", "participant_of", "role"]
    nobody = read(w, "Какая погода?")
    assert (nobody.state, nobody.reason, nobody.facts, nobody.lines) == ("none_found", "no_seeds", [], [])
    assert all(read(w, q).counters["seeds_passage"] == 0 for q in ("Какие задачи у Тимура?", "Какая погода?"))


def test_a_question_naming_nobody_has_no_seed_and_the_owner_counts_in_the_eight(tmp_path, index):
    names = ["Kestrel", "Marlow", "Tundra", "Vellum", "Quorum", "Sable", "Pylon", "Ember"]
    objects = [(n, "person") for n in names] + [("Dauren Alzhanov", "person", {"owner": True}), ("team", "organization")]
    w = world(tmp_path, index, objects, [dict(kind="link", subject="Kestrel", relation="about", target="Marlow", quote="Kestrel met Marlow")])
    assert read(w, "Who is on the roster?").reason == "no_seeds"
    eight = read(w, " ".join(names) + " my tasks")
    assert eight.counters["seeds_named"] == 8 and eight.owner_seed is False
    seven = read(w, " ".join(names[:7]) + " my tasks")
    assert seven.counters["seeds_named"] == 7 and seven.owner_seed is True


# -- AC-10: the candidates, the order and the lines -----------------------------------------------------------------------------


def hub_world(tmp_path, index, links=30):
    objects = [("Hub Person", "person")] + [(f"Leaf {k}", "task") for k in range(links)]
    assertions = [dict(kind="link", subject="Hub Person", relation="about", target=f"Leaf {k}", quote=f"Link {k} stands") for k in range(links)]
    assertions += [dict(kind="value", subject="Hub Person", relation="state", value="active", quote="The hub state is active"),
                   dict(kind="value", subject="Hub Person", relation="due_date", value="2026-12-20", value_kind="date",
                        quote="The hub is due on 2026-12-20", valid_from="2026-12-20")]
    return world(tmp_path, index, objects, assertions)


def test_a_hub_sends_twelve_facts_its_own_values_first_and_the_counters_add_up(tmp_path, index):
    w = hub_world(tmp_path, index)
    out = read(w, "Hub Person")
    c = out.counters
    assert out.state == "used" and len(out.facts) == 12 and c["depth"] == 1 and c["seeds_passage"] == 0
    assert [f["relation"] for f in out.facts[:2]] == ["state", "due_date"]
    assert c["facts_found"] == 24 and c["facts_not_selected"] == 12 and c["facts_sent"] == 12
    assert c["facts_found"] == sum(c[k] for k in (
        "facts_trashed", "facts_kind_other", "facts_no_source", "facts_not_allowed", "join_none", "facts_withheld", "facts_duplicate",
        "facts_beyond_text", "facts_name_withheld", "facts_value_withheld", "facts_not_selected", "facts_capped", "facts_sent"))
    assert all(len(line.encode()) <= 300 for line in out.lines)


def test_two_named_seeds_send_six_and_six_and_the_link_between_them_once(tmp_path, index):
    objects = [("Alpha Seed", "person"), ("Bravo Seed", "person")] + [(f"A leaf {k}", "task") for k in range(10)] + [
        (f"B leaf {k}", "task") for k in range(10)]
    assertions = [dict(kind="link", subject="Alpha Seed", relation="about", target=f"A leaf {k}", quote=f"Alpha link {k} stands") for k in range(10)]
    assertions += [dict(kind="link", subject="Bravo Seed", relation="about", target=f"B leaf {k}", quote=f"Bravo link {k} stands") for k in range(10)]
    assertions += [dict(kind="link", subject="Alpha Seed", relation="about", target="Bravo Seed", quote="Alpha works with Bravo")]
    w = world(tmp_path, index, objects, assertions)
    out = read(w, "Alpha Seed and Bravo Seed")
    sides = [f["subject"]["name"] for f in out.facts]
    assert len(out.facts) == 12 and sides.count("Alpha Seed") == 6 and sides.count("Bravo Seed") == 6
    between = [f for f in out.facts if f["object"] and f["object"]["name"] == "Bravo Seed" and f["subject"]["name"] == "Alpha Seed"]
    assert len(between) == 1 and out.counters["facts_found"] == 21


def test_every_fact_says_its_dates_and_whether_it_is_current(tmp_path, index):
    objects = [("Dated Task", "task"), ("Old Team", "organization"), ("Team Two", "organization"), ("Gone Team", "organization")]
    assertions = [
        dict(kind="value", subject="Dated Task", relation="due_date", value="2026-11-30", value_kind="date", status="superseded",
             quote="The earlier due date was 2026-11-30", valid_from="2026-11-02"),
        dict(kind="value", subject="Dated Task", relation="due_date", value="2026-12-15", value_kind="date",
             quote="The task is due on 2026-12-15", valid_from="2026-12-15"),
        dict(kind="value", subject="Dated Task", relation="state", value="open", quote="The task is open"),
        dict(kind="value", subject="Dated Task", relation="date", value="2027-01-01", value_kind="date", quote="It ends in 2027",
             time_kind="ends", valid_from="2026-12-01"),
        dict(kind="link", subject="Dated Task", relation="member_of", target="Old Team", quote="The task left the old team",
             status="superseded"),
        dict(kind="link", subject="Dated Task", relation="member_of", target="Team Two", quote="The task joined team two",
             status="withdrawn"),
        dict(kind="link", subject="Dated Task", relation="about", target="Gone Team", quote="Contradicted claim", status="contradicted"),
    ]
    w = world(tmp_path, index, objects, assertions)
    out = read(w, "Dated Task")
    text = "\n".join(out.lines)
    assert out.counters["facts_found"] == 5                       # withdrawn and contradicted are never read
    assert re.search(r"due date: 2026-12-15 \| on 2026-12-15 \| current \| passage \d+", text)
    assert re.search(r"due date: 2026-11-30 \| on 2026-11-02 \| no longer current \| passage \d+", text)
    assert re.search(r"state: open \| no dates \| current", text)
    assert re.search(r"date: 2027-01-01 \| from 2026-12-01 \| current", text)         # kind `ends` with only `valid_from`
    assert re.search(r"member of → organization \"Old Team\" \| no dates \| no longer current", text)
    assert out.counters["facts_earlier_sent"] == 2
    current = {f["assertion"]: f["current"] for f in out.facts}
    assert sorted(current.values()) == [False, False, True, True, True]
    assert order_of(out, "due date: 2026-12-15") < order_of(out, "due date: 2026-11-30")      # current before not current


def order_of(out, part):
    return next(i for i, line in enumerate(out.lines) if part in line)


def test_a_value_that_returned_is_current_beside_its_earlier_copy(tmp_path, index):
    objects = [("Return Task", "task")]
    same = dict(kind="value", subject="Return Task", relation="state", value="open", quote="The task is open")
    w = world(tmp_path, index, objects, [
        dict(same, status="superseded"), dict(kind="value", subject="Return Task", relation="state", value="closed", status="superseded",
                                              quote="The task is closed"),
        dict(same, status="current")])
    out = read(w, "Return Task")
    states = {(f["value"], f["current"]) for f in out.facts}
    assert ("open", True) in states and ("open", False) in states and ("closed", False) in states
    assert out.counters["facts_duplicate"] == 0 and out.counters["facts_earlier_sent"] == 2


def test_the_duplicate_key_still_hides_a_second_copy_of_the_same_current_value(tmp_path, index):
    objects = [("Dup Task", "task")]
    w = world(tmp_path, index, objects, [dict(kind="value", subject="Dup Task", relation="state", value="open", quote="The task is open"),
                                       dict(kind="value", subject="Dup Task", relation="state", value="open", quote="Again the task is open")])
    out = read(w, "Dup Task")
    assert len(out.facts) == 1 and out.counters["facts_duplicate"] == 1


# -- the split of the read, the selection by code ---------------------------------------------------------------------------------


def test_the_read_returns_candidates_and_each_read_logs_one_graph_read(tmp_path, index, capfd):
    w = hub_world(tmp_path, index)
    got = w.reader.read(OP, "Hub Person", [], index, REQUEST, False)
    assert not got.done and len(got.candidates) == 24 and isinstance(got.seeds, Seeds) and got.seeds.named
    first = got.candidates[0]
    assert (first.relation, first.current, first.sourced, first.rank) == ("state", True, False, 0)
    assert first.line.startswith('person "Hub Person" — state: active | no dates | current') and "[G" not in first.line
    assert "passage" not in first.line and first.quote == "The hub state is active"
    assert capfd.readouterr().err.count("GRAPH_READ") == 0
    chosen = select_by_code(got.candidates, got.seeds)
    assert [c.key for c in chosen] == [c.key for c in got.candidates[:12]]
    out = w.reader.finish(got, chosen, {"by": "code_not_configured", "scored": 0, "below": 0, "ms": 0, "cost": None})
    err = capfd.readouterr().err
    assert err.count("GRAPH_READ") == 1 and "facts_selected_by=code_not_configured" in err and out.state == "used"
    ended = w.reader.read(OP, "Какая погода?", [], index, REQUEST, False)
    assert ended.done and ended.outcome.reason == "no_seeds" and capfd.readouterr().err.count("GRAPH_READ") == 1
    gone = GraphReader(None).read(OP, "x", [], index, REQUEST, False)
    assert gone.done and gone.outcome.state == "not_configured" and capfd.readouterr().err.count("GRAPH_READ") == 1


def test_finish_takes_only_candidates_it_gave_in_the_order_returned_at_most_twelve(tmp_path, index):
    w = hub_world(tmp_path, index)
    got = w.reader.read(OP, "Hub Person", [], index, REQUEST, False)
    foreign = type(got.candidates[0])(**{**got.candidates[0].__dict__, "key": "not-ours"})
    chosen = [foreign, *reversed(got.candidates[:13]), got.candidates[0]]
    out = w.reader.finish(got, chosen)
    assert len(out.facts) == 12 and "not-ours" not in {f["assertion"] for f in out.facts}
    assert [f["assertion"] for f in out.facts] == [c.key for c in reversed(got.candidates[:13])][:12]
    assert [line[:5] for line in out.lines][:2] == ["[G1] ", "[G2] "] and out.counters["facts_not_selected"] == 12
    empty = w.reader.read(OP, "Hub Person", [], index, REQUEST, False)
    none = w.reader.finish(empty, [])
    assert (none.state, none.reason) == ("none_found", "none_selected") and none.facts == []


# -- AC-5: a table in a note: the quote's forms ------------------------------------------------------------------------------------


TABLE_UNIT = "Item | Qty | Note\nMilk | 2 | R&D kitchen\nBread |  | morning shift\nThe code INV_2024_001 is open."


def test_a_quote_written_in_the_notes_markup_joins_the_unit_that_holds_its_plain_text(tmp_path, index):
    objects = [("Milk Order", "task"), ("Kitchen", "project"), ("Bread Order", "task"), ("Code Item", "task"), ("Span Item", "task")]
    quotes = ["R&amp;D kitchen", "morning<br>shift", "<td>Milk</td>", "INV\\_2024\\_001", "<td>2</td>\n<td>R&amp;D kitchen</td>"]
    anchors = ["R&D kitchen", "morning shift", "Milk", "INV_2024_001", "2 | R&D kitchen"]
    assertions = [dict(kind="value", subject=s, relation=f"remark_{k}", value=f"v{k}", quote=quote, range_quote=anchor)
                  for k, (s, quote, anchor) in enumerate(zip(["Milk Order", "Kitchen", "Bread Order", "Code Item", "Span Item"],
                                                              quotes, anchors))]
    w = world(tmp_path, index, objects, assertions, text=TABLE_UNIT)
    out = read(w, "Milk Order Kitchen Bread Order Code Item Span Item")
    c = out.counters
    assert c["facts_found"] == 5 and c["facts_sent"] == 4 and c["facts_beyond_text"] == 1
    assert c["facts_found"] == sum(c[k] for k in ("facts_beyond_text", "facts_sent", "facts_no_source", "join_none", "facts_not_selected"))
    sent = {f["subject"]["name"] for f in out.facts}
    assert sent == {"Milk Order", "Kitchen", "Bread Order", "Code Item"}
    assert {f["quote"] for f in out.facts} == {"R&D kitchen", "morning shift", "Milk", "INV_2024_001"}


def test_unit_form_drops_tag_lines_and_reads_cells_the_way_the_unit_does():
    assert unit_form("<tr>\n<td>Milk</td>\n<td>2</td>\n</tr>") == "Milk\n2"
    assert unit_form('<th rowspan="2">A&amp;B</th>') == "A&B"
    assert unit_form("a<br/>b<br />c") == "a b c" and unit_form("R\\&D and INV\\_1") == "R&D and INV_1"
    assert unit_form("plain \\q text") == "plain \\q text" and unit_form("<div>x</div>") == "<div>x</div>"
    assert graph_module.needle_forms("plain") == [graph_module.check_form("plain")]
