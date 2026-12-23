"""The graph reader of SPEC-105: the contract, the join, the seeds, the walk, the block of links, the store's safety."""

from __future__ import annotations

import fcntl
import json
import hashlib
import os
import re
import sqlite3
import time

import pytest

from graph_fixture import Fixture, GRAPH_SRC, add_note, cid, graph_modules, read_all, search_result
from graph_world import REQUEST, World, build, search_passages
from kos_search import graph as graph_module
from kos_search.graph import GraphReader
from kos_search.store import Index

OP = "00000000-0000-0000-0000-0000000000d1"


@pytest.fixture
def index(tmp_path):
    made = Index(tmp_path / "idx").open()
    yield made
    made.close()


@pytest.fixture
def world(tmp_path, index) -> World:
    return build(tmp_path, index)


def read(world, query=None, request=None, transcripts=False, reader=None):
    result, passages = search_passages(world)
    request = dict(request or REQUEST)
    if query:
        request["query"] = query
    reader = reader or GraphReader(str(world.folder))
    return read_all(reader, OP, request["query"], passages, world.index, request, transcripts), passages


def shown(out) -> str:
    return "\n".join(out.lines)


def test_the_join_sends_current_facts_with_the_passage_that_holds_their_quote(world):
    out, passages = read(world)
    c = out.counters
    assert out.state == "used" and out.reason == "-"
    first = out.facts[0]
    assert first["assertion"] == world.keys["main"] and first["relation"] == "assigned_to" and first["current"] is True
    holder = next(p for p in out.passages if p["n"] == first["passage"])
    assert holder["unitId"] == "mdfy-v3-1-f2.2" and holder["origin"] == "graph" and holder["n"] == len(passages) + 1
    # one step from the seeds: Timur Bekov (named), and the owner for the `assigned_to` relation the question's word "задачи" cues
    assert c["facts_stale_epoch"] == 1 and c["join_none"] == 1 and c["facts_no_source"] == 1 and c["facts_trashed"] == 1
    assert c["facts_not_allowed"] == 2 and c["facts_withheld"] == 1 and c["join_quote"] == 1 and c["facts_beyond_text"] == 1
    assert c["facts_duplicate"] == 1 and c["facts_sent"] == 4 and c["depth"] == 1
    terminals = ("facts_trashed", "facts_kind_other", "facts_no_source", "facts_not_allowed", "join_none", "facts_withheld",
                 "facts_duplicate", "facts_beyond_text", "facts_name_withheld", "facts_value_withheld", "facts_not_selected",
                 "facts_capped", "facts_sent")
    assert c["facts_found"] == sum(c[name] for name in terminals)
    text = shown(out)
    assert "lead" not in text and "— role" not in text
    sent = {f["assertion"] for f in out.facts}
    assert not sent & {world.keys[n] for n in ("gone", "code", "trashed", "intrash", "filtered", "speech", "beyond", "dup")}
    assert world.keys["fallback"] in sent and world.keys["stale"] in sent
    every = {p["n"]: p for p in [*passages, *out.passages]}
    for fact in out.facts:
        passage = every[fact["passage"]]
        from kos_search.normal import check_form
        assert check_form(fact["quote"]) in check_form(passage["_model"])
    assert all(len(line.encode()) <= 300 for line in out.lines)
    assert all(re.fullmatch(r"\[G\d+\] .+ \| (?:no longer current|current) \| passage \d+", line) for line in out.lines)
    assert all("| no dates |" in line or re.search(r"\| (on|from|until|[\d-]+ to) ", line) for line in out.lines)


def test_a_transcript_fact_is_sent_when_transcripts_may_go(world):
    out, _ = read(world, transcripts=True)
    assert out.counters["facts_withheld"] == 0 and any(f["assertion"] == world.keys["speech"] for f in out.facts)


def test_seeds_are_the_named_objects_then_the_passage_objects_and_the_owner_last(world):
    out, _ = read(world)
    c = out.counters
    assert c["seeds_named"] == 1 and out.owner_seed is True and c["seeds_owner"] == 1
    assert c["depth"] == 1 and len(out.facts) <= 12 and len(out.passages) <= 6
    none, _ = read(world, query="Что говорится про team?")
    assert none.counters["seeds_named"] == 0 and none.counters["seeds_owner"] == 1        # "team" is held by nine objects
    nobody, _ = read(world, query="Какая погода?")
    assert nobody.counters["seeds_named"] == 0 and nobody.counters["seeds_prefix"] == 0 and nobody.owner_seed is True


def test_the_example_key_of_the_question_matches_the_alias():
    from kos_search.graph import load_normalizer

    normal = load_normalizer(graph_module.NORMALIZER)
    assert normal.latin_key(normal.stem_word("тимура")) == normal.latin_key(normal.normalise("Timur")) == "timur"


def test_a_hub_gives_at_most_twelve_links_and_no_second_step(tmp_path, index):
    c = cid("hub")
    add_note(index, c, [{"id": "h1", "anchor": "x-f1", "text": "Hub text. " + " ".join(f"Link {k} stands." for k in range(40))}])
    spans = {"text": None}
    g = Fixture(tmp_path / "graph")
    hub = g.obj("Hub Person")
    chain = [g.obj(f"Chain {k}", "task") for k in range(5)]
    from graph_fixture import range_of
    sp = {"h1": {"start": 0, "end": 10_000, "text": "Hub text. " + " ".join(f"Link {k} stands." for k in range(40))}}
    for k in range(40):
        target = g.obj(f"Leaf {k}", "task")
        g.link(hub, "about", target, content=c, unit="fragment:1", byte_range=range_of(sp, "h1", f"Link {k} stands."),
               quote=f"Link {k} stands.", epoch=1)
    g.link(chain[0], "about", hub, content=c, unit="fragment:1", byte_range="0-4", quote="Hub text.", epoch=1)
    for a, b in zip(chain, chain[1:]):
        g.link(a, "about", b, content=c, unit="fragment:1", byte_range="0-4", quote="Hub text.", epoch=1)
    g.close()
    del spans
    reader = GraphReader(str(tmp_path / "graph"))
    request = {"query": "Hub Person", "versions": "all", "filters": {}}
    out = read_all(reader, OP, "Hub Person tasks", [], index, request, False)
    assert out.counters["seeds_named"] == 1
    assert out.counters["facts_found"] == 24                       # 24 candidates for a seed, of 41 links
    hub_links = [f for f in out.facts if f["subject"]["name"] == "Hub Person"]
    assert len(out.facts) == 12 and len(hub_links) >= 11 and out.counters["depth"] == 1 and out.counters["facts_not_selected"] == 12
    assert all(f["subject"]["name"] != "Chain 3" and not (f["object"] and f["object"]["name"] == "Chain 4") for f in out.facts)


def test_the_store_states(tmp_path, index, world):
    assert GraphReader(None).probe()[0] == "not_configured" and GraphReader("relative/dir").probe()[0] == "not_configured"
    assert GraphReader(str(tmp_path / "nowhere")).probe()[0] == "absent"
    assert GraphReader(str(world.folder)).probe() == ("configured", "-", len(graph_modules()[0].MIGRATIONS))
    out, _ = read(world, reader=GraphReader(str(tmp_path / "nowhere")))
    assert out.state == "absent"
    out, _ = read(world, reader=GraphReader(None))
    assert out.state == "not_configured" and out.facts == []
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "graph.sqlite").write_bytes(os.urandom(4096))
    out, _ = read(world, reader=GraphReader(str(bad)))
    assert out.state == "unreadable"
    out, _ = read(world, reader=GraphReader(str(world.folder), normalizer_path=tmp_path / "missing.py"))
    assert (out.state, out.reason) == ("unreadable", "normalizer_unloadable")


def change(world, sql, tmp_path, name):
    import shutil

    folder = tmp_path / name
    shutil.copytree(world.folder, folder)
    db = sqlite3.connect(folder / "graph.sqlite", isolation_level=None)
    for statement in sql:
        db.execute(statement)
    db.close()
    return GraphReader(str(folder))


def test_a_newer_store_reads_and_a_store_without_a_column_or_a_marker_does_not(tmp_path, world):
    newer = change(world, ["UPDATE meta SET value = '9' WHERE key = 'schema_version'", "CREATE TABLE extra_table (x TEXT)",
                           "ALTER TABLE idx_objects ADD COLUMN extra_column TEXT"], tmp_path, "newer")
    out, _ = read(world, reader=newer)
    assert out.state == "used" and out.schema_version == 9
    old = change(world, ["ALTER TABLE asrt_assertions DROP COLUMN quote"], tmp_path, "old")
    out, _ = read(world, reader=old)
    assert (out.state, out.reason) == ("schema_mismatch", "asrt_assertions-quote")
    empty = change(world, ["DELETE FROM meta WHERE key = 'test_lake_marker'"], tmp_path, "empty")
    assert read(world, reader=empty)[0].state == "empty"
    many = change(world, [], tmp_path, "many")
    original = graph_module.MAX_ASSERTIONS
    graph_module.MAX_ASSERTIONS = 5
    try:
        assert read(world, reader=many)[0].state == "too_large"
    finally:
        graph_module.MAX_ASSERTIONS = original


def digest(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_reading_never_blocks_locks_or_changes_the_store(tmp_path, world):
    path = world.folder / "graph.sqlite"
    before = digest(path)
    names = {p.name for p in world.folder.iterdir()}
    assert names == {"graph.sqlite"}
    for _ in range(3):
        assert read(world)[0].state == "used"
    assert digest(path) == before
    assert {p.name for p in world.folder.iterdir()} == {"graph.sqlite", "graph.sqlite-wal", "graph.sqlite-shm"}
    assert (world.folder / "graph.sqlite-wal").stat().st_size == 0
    # the graph's own writer opens the folder and commits after the reads
    from graph_fixture import graph_modules

    store, _normalize = graph_modules()
    writer = store.Store.open(world.folder, write=True)
    writer.conn.execute("BEGIN IMMEDIATE")
    writer.conn.execute("UPDATE meta SET value = value WHERE key = 'store_id'")
    writer.conn.execute("COMMIT")
    writer.close()


def test_a_reader_runs_beside_an_open_writer_and_a_held_lock(tmp_path, world):
    from graph_fixture import graph_modules

    store, _ = graph_modules()
    writer = store.Store.open(world.folder, write=True, lock=False)
    writer.conn.execute("BEGIN IMMEDIATE")
    writer.conn.execute("INSERT INTO asrt_assertions (key, core, lake_marker, state, subject_id, relation_key, relation_kind, value_kind, "
                        "value, time_kind, precision, reference_rule, origin, file, content_id, note_epoch, run, recorded_on, status, "
                        "entry_order) VALUES ('new','new',?,'written',?,'about','link','object',?,'holds_at','day','none','model','f','c',1,"
                        "'r','d','current',999)", (graph_module and "invented-lake-0001", world.lake["timur"], world.lake["pilot"]))
    lock = os.open(world.folder / "graph.lock", os.O_RDWR | os.O_CREAT)
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    started = time.monotonic()
    out, _ = read(world)
    assert out.state == "used" and out.counters["graph_ms"] < 1500 and time.monotonic() - started < 1.5
    assert out.counters["assertions"] == read(world)[0].counters["assertions"]
    writer.conn.execute("COMMIT")                               # the writer's commit succeeds while reads happened
    assert read(world)[0].counters["assertions"] > out.counters["assertions"]
    fcntl.flock(lock, fcntl.LOCK_UN)
    os.close(lock)
    writer.close()


def test_a_writer_with_frames_not_yet_checkpointed_is_left_unchanged(tmp_path, world):
    from graph_fixture import graph_modules

    store, _ = graph_modules()
    writer = store.Store.open(world.folder, write=True, lock=False)
    writer.conn.execute("PRAGMA wal_autocheckpoint = 0")
    writer.conn.execute("BEGIN IMMEDIATE")
    writer.conn.execute("UPDATE meta SET value = 'x' WHERE key = 'created_at'")
    writer.conn.execute("COMMIT")
    main, wal = world.folder / "graph.sqlite", world.folder / "graph.sqlite-wal"
    assert wal.stat().st_size > 0
    before = (digest(main), digest(wal))
    for _ in range(3):
        assert read(world)[0].state == "used"
    assert (digest(main), digest(wal)) == before
    writer.close()


def test_the_contract_holds_for_a_store_made_by_the_graphs_own_migrations(tmp_path):
    from graph_fixture import graph_modules

    store, _ = graph_modules()
    made = store.Store.open(tmp_path / "g", write=True, lock=False)
    made.set_meta("test_lake_marker", "m")
    made.close()
    assert str(GRAPH_SRC)
    state, reason, version = GraphReader(str(tmp_path / "g")).probe()
    assert (state, reason, version) == ("configured", "-", len(store.MIGRATIONS))
    journal = sqlite3.connect(tmp_path / "g" / "graph.sqlite").execute("PRAGMA journal_mode").fetchone()[0]
    assert journal == "wal"


def test_a_link_line_names_its_time_and_a_long_name_is_cut(tmp_path, index):
    c = cid("time")
    sp = add_note(index, c, [{"id": "t1", "anchor": "x-f1", "text": "Aigerim leads the pilot. Pilot runs until spring."}])
    g = Fixture(tmp_path / "graph")
    a, b = g.obj("Aigerim Omarova", aliases=("Aigerim",)), g.obj("P" * 200, "project")
    from graph_fixture import range_of
    g.link(a, "part_of", b, content=c, unit="fragment:1", byte_range=range_of(sp, "t1", "Aigerim leads the pilot."),
           quote="Aigerim leads the pilot.", epoch=1, time_kind="starts_and_ends", valid_from="2026-01-01", valid_to="2026-06-30")
    g.close()
    out = read_all(GraphReader(str(tmp_path / "graph")), OP, "Aigerim", [], index, {"versions": "all", "filters": {}}, False)
    assert out.state == "used"
    line = out.lines[0]
    assert "2026-01-01 to 2026-06-30" in line and "part of →" in line and len(line.encode()) <= 300 and "P" * 81 not in line


def test_the_start_logs_the_state_without_the_path_and_the_status_says_it(tmp_path, world, capfd):
    reader = GraphReader.from_environment({"KOS_GRAPH_DATA_DIR": str(world.folder)})
    assert reader.start() == {"state": "configured", "schemaVersion": len(graph_modules()[0].MIGRATIONS)}
    err = capfd.readouterr().err
    assert f"GRAPH_CONFIGURED graph=configured reason=- schema_version={len(graph_modules()[0].MIGRATIONS)}" in err.replace("operation_id=", "").replace("  ", " ") \
        or re.search(rf"GRAPH_CONFIGURED\] operation_id=\S+ graph=configured reason=- schema_version={len(graph_modules()[0].MIGRATIONS)}", err)
    assert str(tmp_path) not in err
    absent = GraphReader.from_environment({"KOS_GRAPH_DATA_DIR": str(tmp_path / "none")})
    assert absent.start() == {"state": "absent", "schemaVersion": 0}
    assert "graph=absent" in capfd.readouterr().err
    assert GraphReader.from_environment({"KOS_GRAPH_DATA_DIR": "relative"}).start()["state"] == "not_configured"
    assert GraphReader.from_environment({}).start()["state"] == "not_configured"


# -- review fixes ----------------------------------------------------------------------------------------------------------------


def test_the_reason_of_a_missing_column_is_a_code_the_server_relay_accepts(world, tmp_path):
    pattern = re.compile(r"^(?:[A-Za-z][A-Za-z0-9_-]{0,63}|-)$")
    for table, columns in {**graph_module.CONTRACT, **graph_module.OPTIONAL}.items():
        for column in columns:
            assert pattern.fullmatch(f"{table}-{column}")
    old = change(world, ["ALTER TABLE asrt_assertions DROP COLUMN quote"], tmp_path, "old")
    assert old.probe() == ("schema_mismatch", "asrt_assertions-quote", 0)
    assert pattern.fullmatch(read(world, reader=old)[0].reason)


def test_a_store_in_a_folder_with_uri_characters_is_read_only_and_nothing_is_created(tmp_path, index):
    c = cid("uri")
    sp = add_note(index, c, [{"id": "u1", "anchor": "x-f1", "text": "Aigerim leads the pilot."}])
    folder = tmp_path / "a#b?c%d e"
    g = Fixture(folder)
    a, b = g.obj("Aigerim Omarova", aliases=("Aigerim",)), g.obj("Pilot", "project")
    from graph_fixture import range_of
    g.link(a, "part_of", b, content=c, unit="fragment:1", byte_range=range_of(sp, "u1", "Aigerim leads the pilot."),
           quote="Aigerim leads the pilot.", epoch=1)
    g.close()
    before = {p.name for p in tmp_path.iterdir()}
    reader = GraphReader(str(folder))
    assert reader.probe() == ("configured", "-", len(graph_modules()[0].MIGRATIONS))
    out = read_all(reader, OP, "Aigerim", [], index, {"versions": "all", "filters": {}}, False)
    assert out.state == "used"
    assert {p.name for p in tmp_path.iterdir()} == before
    assert {p.name for p in folder.iterdir()} <= {"graph.sqlite", "graph.sqlite-wal", "graph.sqlite-shm"}


def invented_hub(tmp_path, index):
    """A hub of 12 links, each of them with 12 links of its own (156 links, more than 60 objects), the quotes spread over eight
    notes of one unit of about 1900 bytes each (more than 6 graph passages, more than 12,000 bytes)."""
    from graph_fixture import range_of

    texts, spans = [], []
    for n in range(8):
        quotes = [f"Fact {n}-{k} stands." for k in range(40)]
        text = " ".join(quotes)
        text = text + " " + "x" * (1900 - len(text.encode()) - 1) if len(text.encode()) < 1900 else text
        cut_id = cid(f"cap-{n}")
        spans.append((cut_id, add_note(index, cut_id, [{"id": f"c{n}", "anchor": f"cap{n}-f1", "text": text}])))
        texts.append(text)
    g = Fixture(tmp_path / "graph")
    hub = g.obj("Capital Hub")
    middle = [g.obj(f"Middle {k}", "task") for k in range(12)]
    count = 0
    for k, lake in enumerate(middle):
        n = count % 8
        cut_id, span = spans[n]
        g.link(hub, "about", lake, content=cut_id, unit="fragment:1", byte_range=range_of(span, f"c{n}", f"Fact {n}-{count // 8} stands."),
               quote=f"Fact {n}-{count // 8} stands.", epoch=1)
        count += 1
        for j in range(12):
            n = count % 8
            cut_id, span = spans[n]
            leaf = g.obj(f"Leaf {k} {j}", "task")
            g.link(lake, "about", leaf, content=cut_id, unit="fragment:1",
                   byte_range=range_of(span, f"c{n}", f"Fact {n}-{count // 8} stands."), quote=f"Fact {n}-{count // 8} stands.",
                   epoch=1)
            count += 1
    g.close()
    return GraphReader(str(tmp_path / "graph")), min(len(t.encode()) for t in texts)


def test_the_walk_stops_at_its_caps_and_the_counters_add_up(tmp_path, index):
    reader, smallest = invented_hub(tmp_path, index)
    assert smallest * 7 > graph_module.MAX_GRAPH_BYTES and 8 > graph_module.MAX_GRAPH_PASSAGES
    out = read_all(reader, OP, "Capital Hub", [], index, {"versions": "all", "filters": {}}, False)
    c = out.counters
    assert out.state == "used"
    assert c["facts_found"] == 12 and c["facts_capped"] > 0 and c["depth"] == 1       # one step: the hub's 12 links, no second hop
    assert c["facts_sent"] == len(out.facts) == c["facts_found"] - c["facts_capped"] <= graph_module.MAX_FACTS
    assert c["graph_passages"] == len(out.passages) == graph_module.MAX_GRAPH_PASSAGES
    assert 0 < c["graph_passage_bytes"] <= graph_module.MAX_GRAPH_BYTES
    assert c["objects_visited"] == 13
    terminals = ("facts_trashed", "facts_kind_other", "facts_no_source", "facts_not_allowed", "join_none", "facts_withheld",
                 "facts_duplicate", "facts_beyond_text", "facts_name_withheld", "facts_value_withheld", "facts_not_selected",
                 "facts_capped", "facts_sent")
    assert c["facts_found"] == sum(c[name] for name in terminals)


def small_world(tmp_path, index, names, *, family="section", owner=None, links=(), kind=None, anchor=None):
    from graph_fixture import range_of

    c = cid("small" + str(tmp_path))
    text = "Aigerim leads the pilot. Pilot runs until spring."
    spans = add_note(index, c, [{"id": "s1", "anchor": anchor or ("x-f1" if family == "section" else "speech-s1"), "family": family,
                                 "segments": (1, 2) if family == "speech" else None, "text": text}],
                     kind=kind or ("media" if family == "speech" else "text"))
    g = Fixture(tmp_path / "graph")
    lakes = [g.obj(name, owner=name == owner) for name in names]
    for left, right in links:
        g.link(lakes[left], "about", lakes[right], content=c, unit="segment:1" if family == "speech" else "fragment:1",
               byte_range=range_of(spans, "s1", "Aigerim leads the pilot."), quote="Aigerim leads the pilot.", epoch=1)
    g.close()
    return GraphReader(str(tmp_path / "graph")), c


def test_a_graph_state_that_is_not_used_carries_no_objects(tmp_path, index):
    from kos_search.answer import budget, passages_of

    reader, c = small_world(tmp_path, index, ["Aigerim Omarova", "Pilot Rollout"], family="speech", links=[(0, 1)])
    result = search_result(index, c)
    passages, _ = passages_of(result, True)
    passages, _ = budget(passages, index)
    query = "Aigerim Omarova Pilot Rollout"
    out = read_all(reader, OP, query, passages, index, {"versions": "all", "filters": {}}, False)
    assert out.counters["seeds_passage"] == 0 and out.counters["seeds_named"] == 2 and out.counters["facts_withheld"] == 1
    assert out.state == "none_found" and out.objects == {} and out.facts == [] and out.passages == []
    allowed = read_all(reader, OP, query, passages, index, {"versions": "all", "filters": {}}, True)
    assert allowed.state == "used" and allowed.objects[passages[0]["n"]]


def test_the_owner_is_the_last_seed_and_never_pushes_out_a_named_one(tmp_path, index):
    names = ["Kestrel", "Marlow", "Tundra", "Vellum", "Quorum", "Sable", "Pylon", "Ember"]
    reader, _ = small_world(tmp_path, index, [*names, "Dauren Alzhanov"], owner="Dauren Alzhanov")
    request = {"versions": "all", "filters": {}}
    eight = read_all(reader, OP, "Kestrel Marlow Tundra Vellum Quorum Sable Pylon Ember my tasks", [], index, request, False)
    assert eight.counters["seeds_named"] == 8 and eight.owner_seed is True          # the owner is always the last seed (B2)
    seven = read_all(reader, OP, "Kestrel Marlow Tundra Vellum Quorum Sable Pylon", [], index, request, False)
    assert seven.counters["seeds_named"] == 7 and seven.owner_seed is True


def run_of(reader, index, world_query="Aigerim"):
    from kos_search.graph import GraphOutcome, _Run, load, load_normalizer

    loaded = load(reader.path, time.monotonic() + 30)
    request = {"versions": "all", "filters": {}}
    passages = [{"n": 1, "contentId": a["content_id"], "unitId": "s1"} for a in loaded.assertions[:1]]
    return _Run(reader, loaded, load_normalizer(graph_module.NORMALIZER), world_query, passages, index, request, False,
                time.monotonic() - 1, GraphOutcome())


def test_a_slow_read_in_the_seeds_the_passage_objects_or_the_index_loop_times_out(tmp_path, index):
    from kos_search.graph import GraphFault

    reader, _ = small_world(tmp_path, index, ["Aigerim Omarova", "Pilot Rollout"], links=[(0, 1)])
    with pytest.raises(GraphFault) as fault:
        run_of(reader, index).find_seeds()
    assert fault.value.state == "timed_out"
    with pytest.raises(GraphFault) as fault:
        run_of(reader, index).passage_objects()
    assert fault.value.state == "timed_out"
    run = run_of(reader, index)
    from kos_search.graph import Seeds

    run.find_seeds, run.passage_objects = (lambda: Seeds(named=[next(iter(run.loaded.objects))])), (lambda: ({}, {}))
    with pytest.raises(GraphFault) as fault:
        run.read()
    assert fault.value.state == "timed_out"


def test_a_name_with_line_breaks_or_control_characters_stays_on_one_line(tmp_path, index):
    reader, _ = small_world(tmp_path, index, ["Line\nBreak\r\nName", "Pilot\u2028Roll\x07out\x00"], links=[(0, 1)])
    out = read_all(reader, OP, "Line Break Name", [], index, {"versions": "all", "filters": {}}, False)
    assert out.state == "used" and len(out.lines) == 1
    line = out.lines[0]
    assert re.fullmatch(r"\[G1\] [^\x00-\x1f\x7f-\x9f\u2028\u2029]+", line)
    assert 'Line Break Name"' in line and 'Pilot Roll out"' in line


# -- dates on one line (SPEC-105, Amendment 1 second part) ---------------------------------------------------------------------


def dated(tmp_path, index, **times):
    c = cid("dated" + str(tmp_path))
    sp = add_note(index, c, [{"id": "d1", "anchor": "x-f1", "text": "Aigerim leads the pilot. Pilot runs until spring."}])
    g = Fixture(tmp_path / "graph")
    a, b = g.obj("Aigerim Omarova", aliases=("Aigerim",)), g.obj("Pilot Rollout", "project")
    from graph_fixture import range_of
    g.link(a, "part_of", b, content=c, unit="fragment:1", byte_range=range_of(sp, "d1", "Aigerim leads the pilot."),
           quote="Aigerim leads the pilot.", epoch=1, **times)
    g.close()
    return read_all(GraphReader(str(tmp_path / "graph")), OP, "Aigerim", [], index, {"versions": "all", "filters": {}}, False)


def test_a_date_with_a_line_break_and_a_tab_is_one_line_and_the_returned_date_stays_as_stored(tmp_path, index):
    out = dated(tmp_path, index, time_kind="holds_at", valid_from="2026-12-\n07\t")
    assert out.state == "used" and len(out.lines) == 1
    line = out.lines[0]
    assert "| on 2026-12- 07 |" in line and re.fullmatch(r"\[G1\] [^\x00-\x1f\x7f-\x9f\u2028\u2029]+", line)
    assert out.facts[0]["validFrom"] == "2026-12-\n07\t"


def test_a_date_of_control_characters_only_is_shown_as_no_date(tmp_path, index):
    out = dated(tmp_path, index, time_kind="starts_and_ends", valid_from="\n\t\x07", valid_to="\u2028")
    assert out.state == "used" and re.fullmatch(r"\[G1\] [^|]+ \| no dates \| current \| passage \d+", out.lines[0])
    only_end = dated(tmp_path / "second", index, time_kind="ends", valid_from="\n", valid_to="2026-06-30")
    assert "| until 2026-06-30 |" in only_end.lines[0]


# -- the 12,000-byte cap binds before the 6-passage cap (SPEC-105, AC-4) ------------------------------------------------------------


def test_the_byte_cap_binds_at_the_third_graph_passage_before_the_six_passage_cap(tmp_path, index):
    from graph_fixture import range_of

    g = Fixture(tmp_path / "graph")
    seed = g.obj("Byte Seed")
    sizes = (4100, 5000, 5900, 5200, 4400)
    for number, size in enumerate(sizes):
        c = cid(f"bytecap-{number}")
        quote = f"Byte fact {number} stands."
        text = quote + " " + "x" * (size - len(quote.encode()) - 1)
        assert size == len(text.encode()) and size < 6000
        sp = add_note(index, c, [{"id": f"b{number}", "anchor": f"bc{number}-f1", "text": text}])
        target = g.obj(f"Byte Target {number}", "task")
        g.link(seed, "about", target, content=c, unit="fragment:1", byte_range=range_of(sp, f"b{number}", quote), quote=quote, epoch=1)
    g.close()
    out = read_all(GraphReader(str(tmp_path / "graph")), OP, "Byte Seed", [], index, {"versions": "all", "filters": {}}, False)
    c = out.counters
    assert out.state == "used" and c["facts_found"] == 5
    assert c["graph_passages"] == len(out.passages) == 2 < graph_module.MAX_GRAPH_PASSAGES
    # the newest links come first (4,400 then 5,200 bytes); any third unit of at least 4,100 bytes passes 12,000
    assert c["graph_passage_bytes"] == 4400 + 5200 <= graph_module.MAX_GRAPH_BYTES and 3 * min(sizes) > graph_module.MAX_GRAPH_BYTES
    assert c["facts_capped"] == 3 and c["facts_sent"] == 2


# -- the contract's new columns (SPEC-105, "The column contract") ---------------------------------------------------------------------


def test_a_store_without_the_runs_material_is_read_and_one_without_the_runs_of_a_name_is_not(tmp_path, world):
    plain = change(world, ["ALTER TABLE run_runs DROP COLUMN material"], tmp_path, "nomaterial")
    out, _ = read(world, reader=plain)
    assert out.state == "used"
    no_run = change(world, ["DROP INDEX idx_keys_norm", "DROP INDEX idx_keys_latin", "DROP INDEX idx_keys_object",
                            "ALTER TABLE idx_keys DROP COLUMN run"], tmp_path, "norun")
    out, _ = read(world, reader=no_run)
    assert (out.state, out.reason) == ("schema_mismatch", "idx_keys-run")
    no_table = change(world, ["DROP TABLE run_runs"], tmp_path, "notable")
    assert read(world, reader=no_table)[0].reason == "run_runs"
    assert "form_kind" in graph_module.CONTRACT["idx_keys"] and "run" in graph_module.CONTRACT["idx_keys"]
    assert graph_module.CONTRACT["run_runs"] == ("run", "source_content_id")


# -- names read from a recording (SPEC-105, "Names read from a recording") -----------------------------------------------------------------

TEXT_NOTE, REC = cid("named-text"), cid("named-recording")
HEX = hashlib.sha256(b"one source").hexdigest()


def named_world(tmp_path, index, *, person_run="run-rec", runs=(("run-rec", REC, "transcripts"),), rows=(), recordings=(), holds=False,
                as_value=False, second_passage=False, person="Aigerim Sadykova", marat=True):
    """A text note whose unit says an onboarding checklist goes to "the new analyst" (or to Aigerim Sadykova when `holds`), a task
    assigned to her, a second task assigned to Marat Ospanov (a text run's name, his passage not holding it), and the runs, the
    extra name rows and the recordings of the index the case asks for. Returns the reader and the search passages."""
    from graph_fixture import range_of
    from kos_search.answer import budget, passages_of

    sentence = "The onboarding checklist goes to " + (f"the new analyst {person}" if holds else "the new analyst")
    units = [{"id": "t1", "anchor": "n-f1", "text": sentence + "."}, {"id": "m1", "anchor": "n-f2", "text": "The pilot report goes to the finance lead."}]
    if second_passage:
        units.append({"id": "t2", "anchor": "n-f3", "text": "The onboarding checklist is in review."})
    spans = add_note(index, TEXT_NOTE, units)
    for number, item in enumerate(recordings):
        add_note(index, item["content"], [{"id": "r", "family": "speech", "anchor": "speech-r", "segments": (1, 2), "text": "Spoken."}],
                 kind=item.get("kind", "media"), reader=item.get("reader", "speech"), in_trash=item.get("in_trash", False),
                 file_ids=item.get("file_ids", ("file-1",)))
    g = Fixture(tmp_path / "graph")
    for run, source, material in runs:
        g.run_row(run, source, material)
    g.run_row("run-text", TEXT_NOTE, "text")
    task, report = g.obj("onboarding checklist", "task", run=None), g.obj("pilot report", "task", run=None)
    who = g.obj(person, run=person_run)
    marat_lake = g.obj("Marat Ospanov", run="run-text")
    person_lake, person = who, who
    for form, run in rows:
        g.key(person_lake, form, run)
    quote = sentence
    if as_value:
        g.value(task, "reviewer", "object", person, content=TEXT_NOTE, unit="fragment:1", byte_range=range_of(spans, "t1", quote),
                quote=quote, epoch=1)
    else:
        g.link(task, "assigned_to", person, content=TEXT_NOTE, unit="fragment:1", byte_range=range_of(spans, "t1", quote), quote=quote,
               epoch=1)
    if marat:
        g.link(report, "assigned_to", marat_lake, content=TEXT_NOTE, unit="fragment:2",
               byte_range=range_of(spans, "m1", "The pilot report goes to the finance lead"), quote="The pilot report goes to the finance lead", epoch=1)
    if second_passage:
        g.link(task, "about", person, content=TEXT_NOTE, unit="fragment:3", byte_range=range_of(spans, "t2", "The onboarding checklist is in review"),
               quote="The onboarding checklist is in review", epoch=1)
    g.close()
    passages, _ = passages_of(search_result(index, TEXT_NOTE), True)
    passages, _ = budget(passages, index)
    return GraphReader(str(tmp_path / "graph")), passages


QUERY = "Who prepares the onboarding checklist and the pilot report?"


def read_named(reader, passages, index, *, transcripts=False, filters=None):
    return read_all(reader, OP, QUERY, passages, index, {"versions": "all", "filters": filters or {}}, transcripts)


def adds_up(c):
    terminals = ("facts_trashed", "facts_kind_other", "facts_no_source", "facts_not_allowed", "join_none", "facts_withheld",
                 "facts_duplicate", "facts_beyond_text", "facts_name_withheld", "facts_value_withheld", "facts_capped", "facts_sent")
    assert c["facts_found"] == sum(c[name] for name in terminals)


def her(out) -> bool:
    return any("Aigerim" in json_text for json_text in [*out.lines, *[f"{f['subject']['name']}{(f['object'] or {}).get('name')}" for f in out.facts]])


def listed(out) -> set[str]:
    return {o["name"] for objects in out.objects.values() for o in objects}


def assert_withheld(out, objects=1):
    c = out.counters
    assert out.state == "used" and c["facts_name_withheld"] == 1 and c["objects_name_withheld"] == objects
    assert not her(out) and "Aigerim" not in shown(out) and "Aigerim Sadykova" not in listed(out)
    assert any("Marat Ospanov" in line for line in out.lines) and any(p for p in out.objects)
    adds_up(c)


def assert_goes(out):
    c = out.counters
    assert out.state == "used" and c["facts_name_withheld"] == 0 and c["objects_name_withheld"] == 0
    assert her(out) and "Aigerim Sadykova" in listed(out)
    adds_up(c)


def test_a_name_row_whose_runs_material_is_transcripts_and_whose_source_the_index_does_not_hold_is_withheld(tmp_path, index):
    reader, passages = named_world(tmp_path, index)
    assert_withheld(read_named(reader, passages, index))


def test_a_source_is_judged_by_its_digest_through_any_of_its_runs(tmp_path, index):
    runs = (("run-1", "sha256:" + HEX, None), ("run-2", "other:" + HEX, "transcripts"))
    reader, passages = named_world(tmp_path, index, person_run="run-1", runs=runs)
    assert_withheld(read_named(reader, passages, index))
    # the same runs with no run of the digest reading transcripts: a null material is read as text
    reader, passages = named_world(tmp_path / "text", index, person_run="run-1", runs=(("run-1", "sha256:" + HEX, None),
                                                                                        ("run-2", "other:" + HEX, "text")))
    assert_goes(read_named(reader, passages, index))


@pytest.mark.parametrize("recording,filters", [
    ({"in_trash": True}, None),
    ({"file_ids": ("file-9",)}, {"file_ids": ["file-1"]}),
    ({}, None),
    ({"reader": "speech", "kind": "text"}, None),
    ({"reader": "harness", "kind": "media"}, None),
], ids=["in_trash", "left_out_by_file_ids", "speech_and_media", "reader_speech", "kind_media"])
def test_a_recording_of_the_index_is_a_recording_whatever_the_trash_and_the_filters(tmp_path, index, recording, filters):
    reader, passages = named_world(tmp_path, index, runs=(("run-rec", REC, None),), recordings=[{"content": REC, **recording}])
    assert_withheld(read_named(reader, passages, index, filters=filters))


def test_a_source_that_is_a_plain_text_note_of_the_index_is_no_recording(tmp_path, index):
    reader, passages = named_world(tmp_path, index, runs=(("run-rec", REC, None),),
                                   recordings=[{"content": REC, "reader": "harness", "kind": "text"}])
    assert_goes(read_named(reader, passages, index))


def test_a_name_row_with_no_run_or_a_run_the_store_does_not_list_may_go(tmp_path, index):
    reader, passages = named_world(tmp_path, index, person_run=None)
    assert_goes(read_named(reader, passages, index))
    reader, passages = named_world(tmp_path / "unknown", index, person_run="run-gone")
    assert_goes(read_named(reader, passages, index))


def test_a_name_read_from_a_recording_and_also_from_text_may_go(tmp_path, index):
    other = cid("the-other-text")
    add_note(index, other, [{"id": "o1", "anchor": "o-f1", "text": "Aigerim Sadykova is here."}], file_ids=("file-o",))
    reader, passages = named_world(tmp_path, index, runs=(("run-rec", REC, "transcripts"), ("run-other", other, "text")),
                                   rows=[("Aigerim Sadykova", "run-other")])
    assert_goes(read_named(reader, passages, index))
    # the graph's model gave it to a text whose note does not hold it: it was not read from there (SPEC-327, B5)
    unheld = read_named(*named_world(tmp_path / "unheld", index, rows=[("Aigerim Sadykova", "run-text")]), index)
    assert unheld.counters["facts_name_withheld"] == 1 and not her(unheld) and "Aigerim" not in shown(unheld)
    only_alias = named_world(tmp_path / "alias", index, rows=[("Aigerim", "run-text")])
    out = read_named(*only_alias[:1], only_alias[1], index)
    assert_withheld(out)                          # an alias of another norm_key is not a row of the name


def test_the_fact_is_sent_when_the_passage_holds_the_name_and_dropped_when_it_does_not(tmp_path, index):
    reader, passages = named_world(tmp_path, index, holds=True)
    assert_goes(read_named(reader, passages, index))
    reader, passages = named_world(tmp_path / "none", index, holds=False)
    assert_withheld(read_named(reader, passages, index))


def test_a_value_of_kind_object_that_shows_such_an_object_is_dropped_too(tmp_path, index):
    reader, passages = named_world(tmp_path, index, as_value=True)
    out = read_named(reader, passages, index)
    assert out.counters["facts_name_withheld"] == 1 and not her(out) and "Aigerim" not in shown(out)
    adds_up(out.counters)
    reader, passages = named_world(tmp_path / "holds", index, as_value=True, holds=True)
    allowed = read_named(reader, passages, index)
    assert allowed.counters["facts_name_withheld"] == 0 and her(allowed) and "reviewer: Aigerim Sadykova" in shown(allowed)


def test_an_object_left_out_of_two_passages_counts_twice(tmp_path, index):
    reader, passages = named_world(tmp_path, index, second_passage=True)
    out = read_named(reader, passages, index)
    c = out.counters
    assert c["facts_name_withheld"] == 2 and c["objects_name_withheld"] == 2
    assert "Aigerim Sadykova" not in listed(out) and not her(out)
    adds_up(c)


def test_with_transcripts_true_nothing_is_withheld(tmp_path, index):
    reader, passages = named_world(tmp_path, index, second_passage=True)
    out = read_named(reader, passages, index, transcripts=True)
    assert out.counters["facts_name_withheld"] == 0 and out.counters["objects_name_withheld"] == 0
    assert her(out) and "Aigerim Sadykova" in listed(out)
    adds_up(out.counters)


def test_the_walk_still_passes_through_such_an_object_and_the_seeds_count_as_before(tmp_path, index):
    reader, passages = named_world(tmp_path, index)
    off = read_named(reader, passages, index)
    on = read_named(reader, passages, index, transcripts=True)
    for name in ("seeds_named", "seeds_passage", "objects_visited", "depth", "facts_found"):
        assert off.counters[name] == on.counters[name], name


# -- whole words, the cap of 12 objects, none_found, the value rule (SPEC-105, Amendment 1 second part, third code review) -----------


def test_a_short_name_inside_another_word_is_not_held_by_the_passage(tmp_path, index):
    reader, passages = named_world(tmp_path, index, person="Ana", holds=False)       # the passage says "the new analyst"
    out = read_named(reader, passages, index)
    assert out.counters["facts_name_withheld"] == 1 and out.counters["objects_name_withheld"] == 1
    assert "Ana" not in listed(out) and not any('"Ana"' in line for line in out.lines)
    adds_up(out.counters)
    reader, passages = named_world(tmp_path / "holds", index, person="Ana", holds=True)     # "...the new analyst Ana."
    out = read_named(reader, passages, index)
    assert out.counters["facts_name_withheld"] == 0 and out.counters["objects_name_withheld"] == 0
    assert "Ana" in listed(out) and any('"Ana"' in line for line in out.lines)


def test_whole_words_are_tested_on_the_normalised_forms_and_an_empty_name_never_matches(tmp_path, index):
    reader, passages = named_world(tmp_path, index)
    from kos_search.graph import _Run, GraphOutcome, load, load_normalizer

    loaded = load(reader.path, time.monotonic() + 30)
    run = _Run(reader, loaded, load_normalizer(graph_module.NORMALIZER), "q", [], index, {"versions": "all", "filters": {}}, False,
               time.monotonic() + 30, GraphOutcome())
    assert run.occurs("Ana", "Ana met the analyst.") and not run.occurs("Ana", "the analyst") and not run.occurs("Ali", "finalized")
    assert not run.occurs("Ян", "январь") and run.occurs("Ян", "Ян пришёл") and run.occurs("Zhanna\nOmarova", "to Zhanna Omarova.")
    assert not run.occurs("", "anything") and not run.occurs(" \n", "anything") and run.occurs("a.b", "see a.b here")


def test_withheld_objects_are_skipped_before_the_cap_of_twelve(tmp_path, index):
    from graph_fixture import range_of
    from kos_search.answer import budget, passages_of

    sentences = [f"Task {k} goes to Person {k}." for k in range(6)] + ["Task 0 also goes to Person 6."]
    spans = add_note(index, TEXT_NOTE, [{"id": "u1", "anchor": "n-f1", "text": " ".join(sentences)}])
    g = Fixture(tmp_path / "graph")
    g.run_row("run-rec", REC, "transcripts")
    g.run_row("run-text", TEXT_NOTE, "text")
    tasks = [g.obj(f"Task {k}", "task", run=None) for k in range(6)]
    people = [g.obj("Aigerim Sadykova", run="run-rec")] + [g.obj(f"Person {k}", run="run-text") for k in range(1, 7)]
    pairs = [(tasks[k], people[k], sentences[k]) for k in range(6)] + [(tasks[0], people[6], sentences[6])]
    for task, person, quote in pairs:
        quote = quote[:-1]
        g.link(task, "assigned_to", person, content=TEXT_NOTE, unit="fragment:1", byte_range=range_of(spans, "u1", quote), quote=quote, epoch=1)
    g.close()
    passages, _ = passages_of(search_result(index, TEXT_NOTE), True)
    passages, _ = budget(passages, index)
    out = read_all(GraphReader(str(tmp_path / "graph")), OP, "Task 0", passages, index, {"versions": "all", "filters": {}}, False)
    assert out.state == "used" and out.counters["facts_name_withheld"] == 1 and out.counters["objects_name_withheld"] == 1
    names = [o["name"] for o in out.objects[1]]
    assert len(names) == 12 and "Aigerim Sadykova" not in names                  # 13 candidates, one withheld: 12 listed
    assert out.counters["seeds_named"] == 1


def test_objects_name_withheld_is_counted_when_no_fact_is_sent(tmp_path, index):
    reader, passages = named_world(tmp_path, index, marat=False)
    out = read_named(reader, passages, index)
    assert out.state == "none_found" and out.objects == {} and out.facts == []
    assert out.counters["facts_name_withheld"] == 1 and out.counters["objects_name_withheld"] == 1
    adds_up(out.counters)


def value_world(tmp_path, index, *, kind="media", subject_run=None, values=("stays near budget", "a lot more"), subject="launch plan"):
    from graph_fixture import range_of

    note = cid("value-note" + str(tmp_path))
    text = "The launch plan stays near budget. Review on Friday."
    spans = add_note(index, note, [{"id": "v1", "anchor": "v-f1", "text": text}], kind=kind, reader="harness")
    g = Fixture(tmp_path / "graph")
    g.run_row("run-v", note, "transcripts" if kind == "media" else "text")
    task = g.obj(subject, "task", run=subject_run)
    for number, value in enumerate(values):
        g.value(task, f"remark_{number}", "text", value, content=note, unit="fragment:1",
                byte_range=range_of(spans, "v1", "The launch plan stays near budget"), quote="The launch plan stays near budget", epoch=1)
    g.close()
    return GraphReader(str(tmp_path / "graph"))


def read_values(reader, index, transcripts=False):
    return read_all(reader, OP, "launch plan", [], index, {"versions": "all", "filters": {}}, transcripts)


def test_a_fact_of_a_recordings_note_waits_for_transcripts_so_the_value_rule_is_not_reached(tmp_path, index):
    # A note of kind `media` holds a transcript, in whatever unit family: its facts are withheld whole while transcripts may not go
    # (the passages' rule and the graph's rule agree; step 7 of the read), before the value rule could test a value.
    out = read_values(value_world(tmp_path, index), index)
    c = out.counters
    assert out.state == "none_found" and c["facts_withheld"] == 2 and c["facts_sent"] == 0 and c["facts_value_withheld"] == 0
    assert out.passages == [] and "stays near budget" not in shown(out) and "a lot more" not in shown(out)
    adds_up(c)
    again = read_values(value_world(tmp_path / "t", index, values=("stays near budget", "a lot more")), index, transcripts=True)
    assert again.counters["facts_withheld"] == 0 and again.counters["facts_value_withheld"] == 0 and again.counters["facts_sent"] == 2
    text_note = read_values(value_world(tmp_path / "x", index, kind="text"), index)
    assert text_note.counters["facts_withheld"] == 0 and text_note.counters["facts_sent"] == 2     # a text note's fact goes


def test_a_fact_of_a_recordings_note_is_counted_once_as_withheld_before_the_name_and_value_rules(tmp_path, index):
    reader = value_world(tmp_path, index, subject_run="run-v", values=("a lot more",), subject="Quarterly rollout")
    out = read_all(reader, OP, "Quarterly rollout", [], index, {"versions": "all", "filters": {}}, False)
    c = out.counters
    assert c["facts_withheld"] == 1 and c["facts_name_withheld"] == 0 and c["facts_value_withheld"] == 0 and c["facts_sent"] == 0
    adds_up(c)


def test_a_date_and_a_link_of_a_recordings_note_are_withheld_whole_with_the_fact(tmp_path, index):
    for link in (False, True):
        out = read_values(moment_world(tmp_path / str(link), index, link=link), index)
        c = out.counters
        assert c["facts_withheld"] == 1 and c["facts_sent"] == 0 and c["facts_moment_withheld"] == 0 and out.facts == []
        assert "Aigerim" not in shown(out) and "2027" not in shown(out)
        adds_up(c)
    allowed = read_values(moment_world(tmp_path / "allowed", index), index, transcripts=True)
    assert allowed.counters["facts_withheld"] == 0 and "Aigerim" in allowed.facts[0]["validFrom"]
    plain = read_values(moment_world(tmp_path / "plain", index, kind="text"), index)           # a text note's date goes
    assert plain.counters["facts_withheld"] == 0 and plain.facts[0]["validFrom"] == "Aigerim's birthday 2027-03-08"


# The value rule and the date rule are a second guard behind step 7 (SPEC-105 Amendment 2): a recording's fact does not reach them
# while transcripts may not go. They are tested on a run directly.


def guard_run(tmp_path, index, *, kind="media", transcripts=False):
    """A run over a store whose one note (`kind`) is a recording or not, and that note's content ID."""
    from kos_search.graph import GraphOutcome, _Run, load, load_normalizer

    reader = value_world(tmp_path, index, kind=kind)
    end = time.monotonic() + 30
    run = _Run(reader, load(reader.path, end), load_normalizer(graph_module.NORMALIZER), "q", [], index,
               {"versions": "all", "filters": {}}, transcripts, end, GraphOutcome())
    return run, cid("value-note" + str(tmp_path))


def value_fact(note, value, kind="text"):
    return {"a": {"content_id": note}, "shown": (kind, value, None)}


def test_the_value_rule_lets_a_recordings_value_go_only_when_the_passage_holds_it_as_whole_words(tmp_path, index):
    run, note = guard_run(tmp_path, index)
    passage = "The launch plan stays near budget. Review on Friday."
    assert run.value_goes(value_fact(note, "stays near budget"), passage)
    assert not run.value_goes(value_fact(note, "a lot more"), passage)
    assert run.value_goes(value_fact(note, "near"), passage) and run.value_goes(value_fact(note, "stays near"), passage)   # whole words
    assert not run.value_goes(value_fact(note, "stays nea"), passage)                                                       # a cut word
    assert run.value_goes(value_fact(note, "Aigerim", kind="member"), passage)       # only text, date and number values are tested
    again, same = guard_run(tmp_path / "t", index, transcripts=True)
    assert again.value_goes(value_fact(same, "a lot more"), passage)
    text, other = guard_run(tmp_path / "x", index, kind="text")
    assert text.value_goes(value_fact(other, "a lot more"), passage)                 # a text note's value goes


def test_the_value_rule_tests_the_whole_value_so_a_name_after_control_characters_or_past_eighty_characters_never_leaves(tmp_path, index):
    run, note = guard_run(tmp_path, index)
    # a value of "budget", 80 control characters and a name: the line would cut after the collapse and show "budget Aigerim..."
    assert not run.value_goes(value_fact(note, "budget" + "\x00" * 80 + " Aigerim will own the launch"),
                              "The launch plan goes ahead with a budget.")
    head = "The launch plan goes ahead with a budget that stays near the plan and the review dates"[:80]
    assert not run.value_goes(value_fact(note, head + " Aigerim Sadykova will own the launch"), head + ".")
    long_value = "The launch plan goes ahead with a budget that stays near the plan and the review dates, all of them."
    assert len(long_value) > 80 and run.value_goes(value_fact(note, long_value), long_value)       # a long value held whole goes


def test_the_date_rule_leaves_out_a_date_a_recordings_passage_does_not_hold(tmp_path, index):
    run, note = guard_run(tmp_path, index)
    plain = "The launch plan goes ahead with a budget."

    def dates(valid_from, valid_to, text, using=run, content=note):
        return using.dates_of({"content_id": content, "valid_from": valid_from, "valid_to": valid_to}, text)

    assert dates("Aigerim's birthday 2027-03-08", None, plain) == (None, None)                    # the reviewer's probe
    assert dates("2027-03-08", None, plain + " On 2027-03-08.") == ("2027-03-08", None)
    assert dates("2027-03-08", "Aigerim 2027-04-01", plain) == (None, None)
    assert dates("2027-03-08", "2027-04-01", "It ends 2027-04-01.") == (None, "2027-04-01")
    assert dates("2026-12-01", "2027-03-08", "It runs from 2026-12-01.") == ("2026-12-01", None)
    again, same = guard_run(tmp_path / "t", index, transcripts=True)
    assert dates("Aigerim's birthday 2027-03-08", None, plain, again, same) == ("Aigerim's birthday 2027-03-08", None)
    text, other = guard_run(tmp_path / "x", index, kind="text")
    assert dates("Aigerim's birthday 2027-03-08", None, plain, text, other) == ("Aigerim's birthday 2027-03-08", None)


def test_a_slow_read_of_the_recordings_times_out(tmp_path, index):
    from kos_search.graph import GraphFault, GraphOutcome, _Run, load, load_normalizer

    reader, passages = named_world(tmp_path, index)
    loaded = load(reader.path, time.monotonic() + 30)
    request = {"versions": "all", "filters": {}}

    def run_with(end, idx=index):
        return _Run(reader, loaded, load_normalizer(graph_module.NORMALIZER), "q", passages, idx, request, False, end, GraphOutcome())

    with pytest.raises(GraphFault) as fault:                       # the deadline has passed before the loops
        run_with(time.monotonic() - 1).recorded_names()
    assert fault.value.state == "timed_out"

    class Slow:
        def __init__(self, pause):
            self.pause = pause

        def __getattr__(self, name):
            return getattr(index, name)

        def recording_contents(self):
            time.sleep(self.pause)
            return index.recording_contents()

    with pytest.raises(GraphFault) as fault:                       # the notes read itself outlasts the deadline
        run_with(time.monotonic() + 0.3, Slow(0.5)).recorded_names()
    assert fault.value.state == "timed_out"


def moment_world(tmp_path, index, *, kind="media", link=False, valid_from="Aigerim's birthday 2027-03-08", valid_to=None,
                 time_kind="holds_at", text="The launch plan goes ahead with a budget."):
    from graph_fixture import range_of

    note = cid("moment" + str(tmp_path))
    spans = add_note(index, note, [{"id": "m1", "anchor": "m-f1", "text": text}], kind=kind, reader="harness")
    g = Fixture(tmp_path / "graph")
    g.run_row("run-m", note, "transcripts" if kind == "media" else "text")
    task = g.obj("launch plan", "task", run=None)
    quote = "The launch plan goes ahead"
    more = dict(content=note, unit="fragment:1", byte_range=range_of(spans, "m1", quote), quote=quote, epoch=1,
                valid_from=valid_from, valid_to=valid_to, time_kind=time_kind)
    if link:
        g.link(task, "about", g.obj("Budget review", "meeting", run=None), **more)
    else:
        g.value(task, "remark", "text", "budget", **more)
    g.close()
    return GraphReader(str(tmp_path / "graph"))


# -- dates that disagree (SPEC-326 B5): a rival counts only if a fact of it could be shown ---------------------------------------------


def due_dates(tmp_path, index, *, second_in_trash=False, second_epoch=1):
    from graph_fixture import range_of
    first, second = cid("rival-a" + str(tmp_path)), cid("rival-b" + str(tmp_path))
    text = "Aigerim hands over the pilot report."
    sp1 = add_note(index, first, [{"id": "d1", "anchor": "x-f1", "text": text}])
    sp2 = add_note(index, second, [{"id": "d1", "anchor": "x-f1", "text": text}], in_trash=second_in_trash)
    g = Fixture(tmp_path / "graph")
    person = g.obj("Aigerim Omarova", aliases=("Aigerim",))
    for content, spans, day, epoch in ((first, sp1, "2026-02-20", 1), (second, sp2, "2026-02-27", second_epoch)):
        g.value(person, "due_date", "date", day, content=content, unit="fragment:1", byte_range=range_of(spans, "d1", text),
                quote=text, epoch=epoch)
    g.close()
    return read_all(GraphReader(str(tmp_path / "graph")), OP, "Aigerim", [], index, {"versions": "all", "filters": {}}, False)


def conflicts_of(out):
    return [f for f in out.facts if "date_conflict" in f.get("marks", [])]


def test_two_visible_dates_that_differ_are_a_conflict_with_both_values(tmp_path, index):
    out = due_dates(tmp_path, index)
    shown_conflicts = conflicts_of(out)
    assert shown_conflicts and {alt["value"] for alt in shown_conflicts[0]["alternatives"]} == {"2026-02-20", "2026-02-27"}


def test_a_date_of_a_note_that_is_not_shown_makes_no_conflict_and_is_not_listed(tmp_path, index):
    out = due_dates(tmp_path, index, second_in_trash=True)
    assert not conflicts_of(out)
    assert "2026-02-27" not in json.dumps([f.get("alternatives") for f in out.facts])


def test_a_date_of_an_earlier_epoch_of_a_note_is_no_rival(tmp_path, index):
    out = due_dates(tmp_path, index, second_epoch=0)
    assert not conflicts_of(out)


# -- names that differ by one letter are not the same name; only a change of script is a transliteration (SPEC-326 B1) ----------------

@pytest.mark.parametrize("name, asked", [("Анна", "Ана"), ("Ана", "Анна"), ("Anna", "Ana"), ("Ana", "Anna"),
                                          ("Mary", "Mari"), ("Mari", "Mary"), ("Ella", "Ela"), ("Ela", "Ella"),
                                          ("Билл", "Бил"), ("Бил", "Билл")])
def test_names_one_letter_apart_in_one_script_seed_nothing(tmp_path, index, name, asked):
    reader, _ = small_world(tmp_path, index, [name, "Dauren Alzhanov"], owner="Dauren Alzhanov")
    out = read_all(reader, OP, f"Что делает {asked}?", [], index, {"versions": "all", "filters": {}}, False)
    assert out.counters["seeds_named"] == 0


def test_a_name_in_another_script_is_a_transliteration_match(tmp_path, index):
    reader, _ = small_world(tmp_path, index, ["Erlan", "Dauren Alzhanov"], owner="Dauren Alzhanov")
    out = read_all(reader, OP, "Что с Эрланом?", [], index, {"versions": "all", "filters": {}}, False)
    assert out.counters["seeds_named"] == 1
