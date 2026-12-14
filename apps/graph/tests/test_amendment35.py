"""SPEC-069 amendment 35 (product decision 384): a task has a definite doer from the world of the notes, and a call of a text to all
its readers is no task; the content's object is named by its file as the app shows it, else by the note's title, else by its content
ID, which stays findable as an alias; a content named by its ID before is renamed on its note's next run, and only then. Invented data
only."""

import datetime as dt

import pytest

from kos_graph import claims as claims_mod, log
from kos_graph.errors import InputRefused
from kos_graph.extraction import (EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION, batch as batch_mod, extractor_version, model as model_mod,
                                  run as run_mod, stage_blocks)
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.registry_view import DEFINITIONS, ModelView
from kos_graph.harness import inputs as harness_inputs

from extraction_support import StubReader, answer, make_note, obj, params, registry_base
from helpers import Env, lake_values
from harness_support import good, items, process as harness_process, stand  # noqa: F401
from test_extraction_cli import CID as CLI_CID, ANSWER, last, process as direct_process

TODAY = dt.date(2026, 11, 12)
CID = "sha256:" + "5" * 64
FILE_NAME = "Lantern teachings, chapter 2.md"
TITLE = "On the lantern path"
BODY = ("# On the lantern path\n\nThe teacher Orvel Tamsin writes that the lantern path asks patience of every reader.\n\n"
        "Every reader should rise before dawn and keep the lantern lit.")
Q = "The teacher Orvel Tamsin writes that the lantern path asks patience of every reader."


# ---- part 2: the narrower Task ---------------------------------------------------------------------------------------------

def test_the_task_definition_names_a_definite_doer_and_excludes_calls_to_all_readers():
    text = DEFINITIONS["task"]
    assert "a definite doer from the world of the notes" in text
    assert "A call, a piece of advice or an exhortation that a text addresses to all its readers or to anyone in general is not a task" in text
    assert "was asked" in text and "an action only reported as done is not a task" in text      # amendment 29's limits stay
    assert "a to-do that the owner of the notes sets counts as promised" in text                   # the reading's N-1
    assert ("nor an instruction between figures of a story, a scripture or an example that the text retells or quotes: they are not "
            "from the world of the notes") in text                                                 # the reading's N-2
    assert "somebody" not in text


def test_every_route_shows_the_new_task_line():
    reg = registry_base()
    view = ModelView(reg)
    line = DEFINITIONS["task"]
    assert f"- Task [under Work]: {line}" in view.render()                      # the single run
    roots = stage_blocks.roots_registry(view)
    assert f"- Task: {line}" in roots                                           # the staged roots pass


def test_the_harness_registry_file_shows_the_new_task_line(tmp_path):
    env = Env(tmp_path)
    view = ModelView(env.reg)
    text = harness_inputs.registry_text(view, env.store, None, False)
    assert f"- Task: {DEFINITIONS['task']}" in text


def test_the_extractor_versions_rose_so_every_note_runs_again_once():
    assert (EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION) == ("2.12", "3.12")
    assert extractor_version(True, "harness") == "3.12.8"


# ---- part 3: the source node's name -----------------------------------------------------------------------------------------

@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Owner Invented", ["I"], run=None, owner=True)
    return e


def note(reader, seed, title=TITLE):
    return make_note(reader, seed, BODY, doc_type="note", people=["Orvel Tamsin"], title=title)


def run_and_enter(env, reader, raw, *, file_name=None, epoch=1, again=False):
    p = params(env.store, model_mod.InjectedSource([answer(obj("a", "person", "Orvel Tamsin", Q))]), reader)
    outcome = run_mod.process_note(p, content_id=CID, note=raw, epoch=epoch, file="FILE-7", file_name=file_name,
                                   modified_at="2026-11-03T12:00:00.000Z", again=again)
    assert outcome.result == "handoff"
    claims_mod.parse_batch(outcome.batch, 1)                       # SPEC-070's own reading of the format
    result = env.enter([outcome.batch], today=TODAY, run=outcome.run)
    run_mod.complete_handoff(p, outcome, result)
    return outcome


def content_lake_id(env):
    return ObjectIndex(env.store).content(CID)["lake_id"]


def content_declaration(outcome):
    return next(d for d in outcome.batch["objects"] if d.get("ref") == f"content:{CID}" or d.get("rename_from") == CID)


def test_a_new_content_is_named_by_its_file_and_keeps_its_content_id_as_an_alias(env):
    reader = StubReader()
    outcome = run_and_enter(env, reader, note(reader, "n1"), file_name=FILE_NAME)
    declared = content_declaration(outcome)
    assert (declared["name"], declared["aliases"], declared["type"]) == (FILE_NAME, [CID], "content")
    lake_id = content_lake_id(env)
    assert env.lake.objs[lake_id]["name"] == FILE_NAME
    assert lake_values(env, lake_id, "Aliases") == [CID]
    mention = next(c for c in outcome.batch["claims"] if c["relation"] == "mentioned_in")
    assert mention["object"] == {"ref": f"content:{CID}"}                     # the source node is the same object as before


def test_without_a_file_name_the_content_is_named_by_the_notes_title(env):
    reader = StubReader()
    outcome = run_and_enter(env, reader, note(reader, "n2"))
    assert (content_declaration(outcome)["name"], content_declaration(outcome)["aliases"]) == (TITLE, [CID])
    assert env.lake.objs[content_lake_id(env)]["name"] == TITLE


def test_without_a_file_name_or_a_title_the_content_is_named_by_its_id_with_no_alias(env):
    reader = StubReader()
    outcome = run_and_enter(env, reader, note(reader, "n3", title=None))
    assert (content_declaration(outcome)["name"], content_declaration(outcome)["aliases"]) == (CID, [])
    lake_id = content_lake_id(env)
    assert env.lake.objs[lake_id]["name"] == CID and lake_values(env, lake_id, "Aliases") == []


def test_a_content_named_by_its_id_before_is_renamed_on_its_notes_next_run_and_then_left_alone(env):
    reader = StubReader()
    run_and_enter(env, reader, note(reader, "n4", title=None))               # as before amendment 35: the hash is the name
    lake_id = content_lake_id(env)
    assert env.lake.objs[lake_id]["name"] == CID
    renames = len([c for c in env.lake.calls if c[0] == "rename"])
    outcome = run_and_enter(env, reader, note(reader, "n4b", title=None), file_name=FILE_NAME, epoch=2)
    declared = content_declaration(outcome)
    assert declared == {"lake_id": lake_id, "name": FILE_NAME, "rename_from": CID, "aliases": [CID]}
    assert [c for c in env.lake.calls if c[0] == "rename"][renames:] == [("rename", {"id": lake_id, "name": FILE_NAME})]
    assert env.lake.objs[lake_id]["name"] == FILE_NAME and lake_values(env, lake_id, "Aliases") == [CID]
    assert ObjectIndex(env.store).content(CID)["lake_id"] == lake_id         # one object: renamed, not made again
    # the same note again commits no Lake event: no second rename, no second alias
    events = env.lake.events
    run_and_enter(env, reader, note(reader, "n4b", title=None), file_name=FILE_NAME, epoch=2, again=True)
    assert env.lake.events == events and len([c for c in env.lake.calls if c[0] == "rename"]) == renames + 1


def test_a_content_renamed_since_in_the_app_keeps_its_name(env):
    reader = StubReader()
    run_and_enter(env, reader, note(reader, "n5", title=None))
    lake_id = content_lake_id(env)
    env.lake.objs[lake_id]["name"] = "Named by hand"                         # the owner renamed it in the app
    run_and_enter(env, reader, note(reader, "n5b", title=None), file_name=FILE_NAME, epoch=2)
    assert env.lake.objs[lake_id]["name"] == "Named by hand"
    assert not [c for c in env.lake.calls if c[0] == "rename"]
    assert lake_values(env, lake_id, "Aliases") == [CID]                    # the content ID is still findable


def test_the_rename_logs_its_lake_id_and_no_name(env, capsys):
    log.setup("00000000-0000-7000-8000-000000000001", 6, "test")
    reader = StubReader()
    run_and_enter(env, reader, note(reader, "n6", title=None))
    capsys.readouterr()
    run_and_enter(env, reader, note(reader, "n6b", title=None), file_name=FILE_NAME, epoch=2)
    err = capsys.readouterr().err
    renamed = [line for line in err.splitlines() if "[OBJECT_RENAMED]" in line]
    assert len(renamed) == 1 and f"lake_id={content_lake_id(env)}" in renamed[0]
    assert "Lantern teachings" not in err and "lantern path" not in err


def test_a_long_file_name_is_cut_to_a_thousand_characters(env):
    reader = StubReader()
    outcome = run_and_enter(env, reader, note(reader, "n7"), file_name="L" * 1200 + ".md")
    assert content_declaration(outcome)["name"] == "L" * 1000
    assert env.lake.objs[content_lake_id(env)]["name"] == "L" * 1000


def facts_of(outcome, raw, reader, *, file_name):
    from kos_graph.extraction import note as note_mod, reference as reference_mod
    read = note_mod.read_note_bytes(raw, reader)
    refs = reference_mod.resolve_references(None, False, None)
    return batch_mod.NoteFacts("FILE-7", CID, 1, outcome.draft["source"]["note_content_id"], refs, read.seeds, False, None,
                               file_name=file_name)


def test_a_fill_or_backfill_batch_never_renames_and_names_a_content_it_makes_by_its_file_when_the_lake_knows_it(env):
    """SPEC-103 C supersedes `by its ID`: a fill or backfill still never renames, but a content it makes takes the file's name when it is given."""
    reader = StubReader()
    raw = note(reader, "n8", title=None)
    outcome = run_and_enter(env, reader, raw)                               # the content's object is named by its ID
    lake_id = content_lake_id(env)
    view = ModelView(env.reg)
    index = ObjectIndex(env.store)
    built = batch_mod.build(facts_of(outcome, raw, reader, file_name=FILE_NAME), outcome.draft, index, view,
                            complete=False, header=False)
    assert not [d for d in built.batch["objects"] if "rename_from" in d or d.get("lake_id") == lake_id]
    env.enter([built.batch], today=TODAY, run=outcome.run)                 # the entry gets nothing to rename
    assert not [c for c in env.lake.calls if c[0] == "rename"] and env.lake.objs[lake_id]["name"] == CID
    # a content with no Lake object yet: a fill or backfill names it by its file when the Lake knows it (SPEC-103 C), never by the note's title
    with env.store.tx():
        env.store.conn.execute("UPDATE idx_contents SET lake_id=NULL WHERE content_id=?", (CID,))
    titled = note(reader, "n8b")
    built = batch_mod.build(facts_of(outcome, titled, reader, file_name=FILE_NAME), outcome.draft, ObjectIndex(env.store), view,
                            complete=False, header=False)
    declared = next(d for d in built.batch["objects"] if d.get("ref") == f"content:{CID}")
    assert (declared["name"], declared["aliases"]) == (FILE_NAME, [CID])
    built = batch_mod.build(facts_of(outcome, titled, reader, file_name=None), outcome.draft, ObjectIndex(env.store), view,
                            complete=False, header=False)                      # no file name at hand: the content ID, as before
    declared = next(d for d in built.batch["objects"] if d.get("ref") == f"content:{CID}")
    assert (declared["name"], declared["aliases"]) == (CID, [])


# ---- the batch format: a guarded rename ---------------------------------------------------------------------------------------

def batch_with(declaration):
    return {"format": "kos-graph.claims/1",
            "source": {"file": "f", "content_id": CID, "note_epoch": 1, "note_content_id": None,
                       "reference": {"document_date": None, "meeting_date": None, "modified_at": None}, "complete": True},
            "objects": [declaration], "claims": []}


@pytest.mark.parametrize("declaration, ok", [
    ({"lake_id": "o1", "name": "A", "rename_from": "B", "aliases": []}, True),
    ({"lake_id": "o1", "aliases": ["B"]}, True),
    ({"lake_id": "o1", "name": "A"}, False),                                   # a name with nothing to rename from
    ({"lake_id": "o1", "rename_from": "B"}, False),
    ({"lake_id": "o1", "name": "", "rename_from": "B"}, False),
    ({"lake_id": "o1", "name": "A", "rename_from": ""}, False),                # an empty name to rename from
    ({"lake_id": "o1", "name": "A" * 1001, "rename_from": "B"}, False),        # past SPEC-070's 1,000 characters
    ({"ref": "r", "type": "content", "name": "A", "rename_from": "B"}, False),  # a new object is never renamed
])
def test_only_a_declaration_by_lake_id_carries_a_rename_and_only_with_both_names(declaration, ok):
    if ok:
        claims_mod.parse_batch(batch_with(declaration), 1)
    else:
        with pytest.raises(InputRefused):
            claims_mod.parse_batch(batch_with(declaration), 1)


# ---- the command: the name read with the file, on both routes ----------------------------------------------------------------

def named_files(lake, name):
    original = lake.t_get_object

    def get_object(id):
        view = original(id)
        if id in lake.files:
            view["object"]["name"] = name
        return view
    lake.t_get_object = get_object


def content_objects(lake):
    content_types = {oid for oid, o in lake.objs.items() if o["name"] == "Content" and "system:type" in o["typeIds"]}
    return [o for o in lake.objs.values() if set(o["typeIds"]) & content_types]


def test_process_names_the_source_node_by_the_files_name_in_the_app(tmp_path, capsys, monkeypatch):
    from test_extraction_cli import stand as cli_stand
    lake, data, answers, _ = cli_stand.__wrapped__(tmp_path, capsys, monkeypatch)
    named_files(lake, FILE_NAME)
    code, out, _ = direct_process(lake, data, capsys, "--content-id", CLI_CID, "--answer-file", answers, "--today", "2027-02-01")
    assert code == 0 and last(out)["done"] == 1
    [content] = content_objects(lake)
    assert content["name"] == FILE_NAME


def test_the_harness_route_names_the_source_node_the_same_way(stand, capsys):  # noqa: F811
    lake, data, tmp = stand
    named_files(lake, FILE_NAME)
    code, out, _ = harness_process(lake, data, capsys, tmp, {1: good(), 2: items(changed=False)})
    assert code == 0 and last(out)["done"] == 1
    [content] = content_objects(lake)
    assert content["name"] == FILE_NAME
