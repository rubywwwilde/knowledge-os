"""SPEC-326 B4 (code defects found at the acceptance): identity of link ends, per mention, and what the writer is told. Invented text only."""

from extraction_support import link, obj
from kos_graph.extraction.index import ObjectIndex
from test_second_look import Stand


def facts(run):
    return {f["relation"]: f for f in run.draft["claimEvidence"]["facts"]}


def stand_with(tmp_path, *people):
    stand = Stand(tmp_path)
    with stand.env.store.tx():
        index = ObjectIndex(stand.env.store)
        for name, aliases in people:
            index.add_object("person", name, aliases, run=None)
    return stand


def test_a_link_end_by_a_label_that_several_same_name_objects_share_is_marked_with_candidates(tmp_path):
    stand = stand_with(tmp_path, ("Ainur", ()), ("Ainur", ()))
    text = "Ainur will carry the boxes."
    items = [obj("t", "task", "Carry the boxes", text), link("l", "assigned_to", "t", "K-0001", text, doer_text="Ainur")]
    evidence = facts(stand.run(1, text, items))["assigned_to"]["evidence"]
    assert "identity_unresolved" in evidence["marks"] and evidence["candidates"] == ["Ainur"]


def test_a_link_end_by_a_label_follows_the_decision_of_the_object_item_of_the_same_name(tmp_path):
    stand = stand_with(tmp_path, ("Ainur", ()), ("Ainur", ()))
    text = "Ainur will carry the boxes."
    items = [obj("t", "task", "Carry the boxes", text), obj("a", "person", "Ainur", text, match="K-0002"),
             link("l", "assigned_to", "t", "K-0001", text, doer_text="Ainur")]
    run = stand.run(1, text, items)
    item = next(i for i in run.draft["items"] if i["id"] == "a")
    claim = next(c for c in run.batch["claims"] if c["relation"] == "assigned_to")
    known = ObjectIndex(stand.env.store).get(item["object_id"])
    ends = {part.get("lake_id") or part.get("ref") for part in (claim["subject"], claim["object"])}
    assert {known.ref, known.lake_id} & ends
    labelled = ObjectIndex(stand.env.store).get(run.draft["given"]["labels"]["K-0001"])
    assert not {labelled.ref, labelled.lake_id} & ends


def given_stand(tmp_path, *people):
    """People with their given-name keys, as the store holds them after an extraction."""
    stand = Stand(tmp_path)
    ids = []
    with stand.env.store.tx():
        index = ObjectIndex(stand.env.store)
        for name, aliases, given in people:
            oid = index.add_object("person", name, aliases, run=None).object_id
            index.set_given(oid, given)
            ids.append(oid)
    return stand, ids


def test_a_doer_named_by_a_given_name_two_persons_share_is_marked_with_both_candidates(tmp_path):
    stand, _ = given_stand(tmp_path, ("Berik Aman", ["Berik"], "berik"), ("Berik Zhan", [], "berik"))
    text = "Berik will print the badges."
    items = [obj("t", "task", "Print the badges", text), obj("b", "person", "Berik Aman", text, match="K-0001", aliases=["Berik"]),
             link("l", "assigned_to", "t", "b", text, doer_text="Berik")]
    evidence = facts(stand.run(1, text, items))["assigned_to"]["evidence"]
    assert "identity_unresolved" in evidence["marks"] and "doer_not_named" not in evidence["marks"]
    assert {"Berik Aman", "Berik Zhan"} <= set(evidence["candidates"])


def test_a_shared_given_name_alias_is_not_a_strong_form_that_names_another_person(tmp_path):
    stand, _ = given_stand(tmp_path, ("Berik Aman", ["Berik"], "berik"), ("Berik Zhan", [], "berik"))
    text = "Berik Zhan will print the badges."
    items = [obj("t", "task", "Print the badges", text), obj("z", "person", "Berik Zhan", text, match="K-0002"),
             obj("b", "person", "Berik Aman", "Berik Aman", match="K-0001", aliases=["Berik"]),
             link("l", "assigned_to", "t", "z", text, doer_text="Berik Zhan")]
    evidence = facts(stand.run(1, text + "\n\nBerik Aman is away.", items))["assigned_to"]["evidence"]
    assert "doer_not_named" not in evidence["marks"]


def test_a_person_with_an_older_pair_does_not_mark_every_link(tmp_path):
    stand, ids = given_stand(tmp_path, ("Ainur Seit", [], "ainur"), ("Ainur Seit Jr", [], "ainur"))
    with stand.env.store.tx():
        ObjectIndex(stand.env.store).add_pair(ids[0], ids[1], "run")
    text = "Ainur Seit will carry the boxes."
    items = [obj("t", "task", "Carry the boxes", text), obj("a", "person", "Ainur Seit", text, match="K-0001"),
             link("l", "assigned_to", "t", "a", text, doer_text="Ainur Seit")]
    evidence = facts(stand.run(1, text, items))["assigned_to"]["evidence"]
    assert "identity_unresolved" not in evidence["marks"]


def test_a_date_item_about_a_task_becomes_its_due_date(tmp_path):
    from extraction_support import date
    text = "Berik will print the badges by 15 May 2031."
    items = [obj("p", "person", "Berik Aman", text), obj("t", "task", "Print the badges", text),
             link("a", "assigned_to", "t", "p", text, doer_text="Berik"), date("d", "t", "15 May 2031", "ends", text)]
    run = Stand(tmp_path).run(1, text, items)
    assert "due_date" in facts(run)


def test_the_extractions_own_dated_header_item_is_the_reference_when_the_header_date_does_not_resolve(tmp_path):
    from extraction_support import date, value
    header = "2025 жылғы 12 наурыз"
    text = f"Күні: {header}\n\nBerik will print the badges by 9 тамыз."
    items = [obj("p", "person", "Berik Aman", text), obj("t", "task", "Print the badges", text), obj("m", "meeting", "Kickoff", f"Күні: {header}"),
             link("a", "assigned_to", "t", "p", "Berik will print the badges by 9 тамыз.", doer_text="Berik"),
             date("d", "m", header, "holds_at", f"Күні: {header}", reading={"year": 2025, "month": 3, "day": 12}),
             value("v", "t", "due_date", "9 тамыз", "Berik will print the badges by 9 тамыз.", reading={"year": None, "month": 8, "day": 9})]
    run = Stand(tmp_path).run(1, text, items, note_date=header)
    entry = facts(run)["due_date"]["evidence"]["dates"][0]
    assert entry["resolved"] == "2025-08-09" and entry["rule"] == "document_date"


def test_a_speaker_given_as_an_item_id_is_resolved_to_its_name_before_the_unit_check(tmp_path):
    text = "Aigerim: Berik will print the badges."
    items = [obj("b", "person", "Berik Aman", text), obj("s", "person", "Aigerim Sadu", text, aliases=["Aigerim"]), obj("t", "task", "Print the badges", text),
             link("l", "assigned_to", "t", "b", text, doer_text="Berik", modality="reported", speaker="s")]
    evidence = facts(Stand(tmp_path).run(1, text, items))["assigned_to"]["evidence"]
    assert evidence["speaker"] == "Aigerim Sadu" and "speaker_unconfirmed" not in evidence["marks"]


def test_a_doer_text_equal_to_an_alias_the_model_gave_names_the_doer(tmp_path):
    text = "Berik Aman is away. Бериктің айтуынша, the badges will be printed."
    items = [obj("b", "person", "Berik Aman", text, aliases=["Бериктің"]), obj("t", "task", "Print the badges", text),
             link("l", "assigned_to", "t", "b", text, doer_text="Бериктің")]
    evidence = facts(Stand(tmp_path).run(1, text, items))["assigned_to"]["evidence"]
    assert "doer_not_named" not in evidence["marks"]


def test_a_plain_name_line_is_a_turn_and_the_turns_stay_when_the_owner_is_silent(tmp_path):
    text = "Aigerim Sadu: the badges are late.\nBerik Aman: I will print the badges."
    items = [obj("b", "person", "Berik Aman", text), obj("s", "person", "Aigerim Sadu", text), obj("t", "task", "Print the badges", text),
             link("l", "assigned_to", "t", "b", "Berik Aman: I will print the badges.", doer_text=None)]
    evidence = facts(Stand(tmp_path).run(1, text, items))["assigned_to"]["evidence"]
    assert "doer_not_named" not in evidence["marks"] and evidence["actor"] == "Berik Aman"


def test_a_date_that_ends_a_task_is_its_due_date_but_a_completed_one_or_a_holds_at_one_is_not(tmp_path):
    from extraction_support import date
    for n, (kind, modality, expected) in enumerate([("ends", None, True), ("ends", "completed", False), ("holds_at", None, False)]):
        text = "Berik printed the badges on 15 May 2031."
        extra = {"modality": modality} if modality else {}
        items = [obj("p", "person", "Berik Aman", text), obj("t", "task", "Print the badges", text),
                 link("a", "assigned_to", "t", "p", text, doer_text="Berik"), date("d", "t", "15 May 2031", kind, text, **extra)]
        assert ("due_date" in facts(Stand(tmp_path / str(n)).run(1, text, items))) is expected


def test_a_same_name_item_of_another_type_does_not_decide_a_label(tmp_path):
    stand = stand_with(tmp_path, ("Ainur", ()), ("Ainur", ()))
    text = "Ainur will carry the boxes."
    items = [obj("t", "task", "Carry the boxes", text), obj("a", "organization", "Ainur", text),
             link("l", "assigned_to", "t", "K-0001", text, doer_text="Ainur")]
    run = stand.run(1, text, items)
    labelled = ObjectIndex(stand.env.store).get(run.draft["given"]["labels"]["K-0001"])
    claim = next(c for c in run.batch["claims"] if c["relation"] == "assigned_to")
    assert {labelled.ref, labelled.lake_id} & {part.get("lake_id") or part.get("ref") for part in (claim["subject"], claim["object"])}


def test_a_shared_given_name_is_not_marked_once_the_note_has_decided_who_the_person_is(tmp_path):
    stand, _ = given_stand(tmp_path, ("Berik Aman", [], "berik"), ("Berik Zhan", [], "berik"))
    text = "Berik Aman is here. Berik will print the badges."
    items = [obj("b", "person", "Berik Aman", "Berik Aman is here.", match="K-0001"), obj("t", "task", "Print the badges", text),
             link("l", "assigned_to", "t", "b", "Berik will print the badges.", doer_text="Berik")]
    run = stand.run(1, text, items)
    assert next(i for i in run.draft["items"] if i["id"] == "b")["decision"] == "enriched"
    assert "identity_unresolved" not in facts(run)["assigned_to"]["evidence"]["marks"]


def test_a_speaker_label_with_no_strong_form_is_an_unconfirmed_speaker_not_a_crash(tmp_path, monkeypatch):
    from kos_graph.extraction import index as index_mod
    monkeypatch.setattr(index_mod.Known, "strong_forms", lambda self: [])
    stand = stand_with(tmp_path, ("Berik", ()))
    text = "K-0001 said Berik will print the badges."   # the note holds the label itself, so the unit check passes
    items = [obj("t", "task", "Print the badges", text),
             link("l", "assigned_to", "t", "K-0001", text, doer_text="Berik", modality="reported", speaker="K-0001")]
    evidence = facts(stand.run(1, text, items))["assigned_to"]["evidence"]
    assert evidence["speaker"] is None and "speaker_unconfirmed" in evidence["marks"]
