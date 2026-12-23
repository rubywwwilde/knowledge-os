import pytest

from fakelake import FakeLake

from kos_graph import guard
from kos_graph.errors import LakeAddressRefused, TestLakeRefused
from kos_graph.guard import connect_test_lake, mark_test_lake
from kos_graph.lake import LakeClient, LakeWriter, check_url
from kos_graph.store import Store


URL = "http://127.0.0.1:1/mcp"


def fresh(tmp_path, name="s"):
    return Store.open(tmp_path / name), FakeLake()


def test_mark_creates_two_events_and_binds_the_store(tmp_path):
    store, lake = fresh(tmp_path)
    client = LakeClient(URL, "r", transport=lake)
    marker = mark_test_lake(client, store)
    assert lake.events == 2 and store.marker == marker
    assert lake.find("test-lake:" + marker)
    connect_test_lake(URL, "r", store, True, lake)


def test_mark_refuses_a_bound_store_and_a_lake_that_is_not_empty(tmp_path):
    store, lake = fresh(tmp_path)
    mark_test_lake(LakeClient(URL, "r", transport=lake), store)
    other = Store.open(tmp_path / "second")
    with pytest.raises(TestLakeRefused) as e:
        mark_test_lake(LakeClient(URL, "r", transport=lake), other)
    assert e.value.reason == "lake_not_empty"
    with pytest.raises(TestLakeRefused) as e:
        mark_test_lake(LakeClient(URL, "r", transport=lake), store)
    assert e.value.reason == "store_already_bound"
    used, lake2 = fresh(tmp_path, "third")
    lake2.t_create_object("something")
    before = lake2.events
    with pytest.raises(TestLakeRefused) as e:
        mark_test_lake(LakeClient(URL, "r", transport=lake2), used)
    assert e.value.reason == "lake_not_empty" and lake2.events == before


def test_a_lake_with_a_type_of_its_own_is_not_empty(tmp_path):
    store, lake = fresh(tmp_path)
    lake.t_create_type("books")
    with pytest.raises(TestLakeRefused) as e:
        mark_test_lake(LakeClient(URL, "r", transport=lake), store)
    assert e.value.reason == "lake_not_empty"


@pytest.mark.parametrize("case,reason", [
    ("flag", "flag_missing"), ("url", "not_loopback"), ("unbound", "store_not_bound"), ("no_marker", "no_marker"),
    ("mismatch", "marker_mismatch"), ("ambiguous_type", "marker_ambiguous"), ("ambiguous_object", "marker_ambiguous"),
])
def test_the_guard_refuses_and_calls_no_write_tool(tmp_path, case, reason):
    store, lake = fresh(tmp_path)
    mark_test_lake(LakeClient(URL, "r", transport=lake), store)
    other_lake, url, flag = lake, URL, True
    if case == "flag":
        flag = False
    elif case == "url":
        url = "http://192.0.2.1:8810/mcp"
    elif case == "unbound":
        store = Store.open(tmp_path / "unbound")
    elif case == "no_marker":
        other_lake = FakeLake()
        other_lake.t_create_object("mine")
    elif case == "mismatch":
        other_lake = FakeLake()
        mark_test_lake(LakeClient(URL, "r", transport=other_lake), Store.open(tmp_path / "other"))
    elif case == "ambiguous_type":
        lake.t_create_type(guard.MARKER_TYPE)
    elif case == "ambiguous_object":
        tid = lake.find(guard.MARKER_TYPE)[0]["id"]
        lake.t_create_object("test-lake:x", tid)
    writes_before = len(other_lake.writes())
    with pytest.raises(TestLakeRefused) as e:
        connect_test_lake(url, "r", store, flag, other_lake)
    assert e.value.reason == reason and e.value.exit_code == 4
    assert len(other_lake.writes()) == writes_before


def test_no_connection_for_a_flag_or_an_address_refusal(tmp_path):
    store, lake = fresh(tmp_path)
    mark_test_lake(LakeClient(URL, "r", transport=lake), store)
    n = len(lake.calls)
    for url, flag in ((URL, False), ("http://192.0.2.1:8810/mcp", True), ("https://127.0.0.1:1/mcp", True)):
        with pytest.raises(TestLakeRefused):
            connect_test_lake(url, "r", store, flag, lake)
    assert len(lake.calls) == n


def test_write_tools_exist_only_on_the_writer(tmp_path):
    client = LakeClient(URL, "r", transport=FakeLake())
    assert not hasattr(client, "add_value") and not hasattr(client, "create_object")
    with pytest.raises(TypeError):
        LakeWriter(client, object())
    with pytest.raises(ValueError):
        client._read("add_value")


@pytest.mark.parametrize("url,ok", [("http://127.0.0.1:8810/mcp", True), ("http://localhost:1/mcp", True),
                                     ("http://[::1]:1/mcp", True), ("http://192.0.2.1/mcp", False),
                                     ("https://127.0.0.1/mcp", False), ("http://example.com/mcp", False)])
def test_loopback_only(url, ok):
    if ok:
        assert check_url(url) == url
    else:
        with pytest.raises(LakeAddressRefused):
            check_url(url)


# ---- the marking of a Lake in use (`--with-files`)

def in_use(lake):
    """Things a person has in the Lake already: objects of `thing`, an object with a value, and a text value on it."""
    first = lake.t_create_object("report")
    lake.t_create_object("notes")
    prop = lake.t_create_property("system:thing", "remark", "texts")["property"]["propertyId"]
    lake.t_add_value(first["id"], prop, {"text": "kept", "formatId": "system:plaintext"})
    return first["id"]


def mark_with_files(tmp_path, lake, name="s"):
    store = Store.open(tmp_path / name)
    return store, guard.mark_with_files(LakeClient(URL, "r", transport=lake), store)


def test_a_lake_in_use_is_marked_and_nothing_there_changes(tmp_path):
    lake = FakeLake()
    in_use(lake)
    before, objects = lake.events, [o["name"] for o in lake.t_list_objects()["objects"]]
    store, (marker, how) = mark_with_files(tmp_path, lake)
    assert how == "new" and lake.events == before + 2 and store.marker == marker
    assert [o["name"] for o in lake.t_list_objects()["objects"]][:len(objects)] == objects
    connect_test_lake(URL, "r", store, True, lake)


def test_a_stop_after_the_type_goes_on_and_a_stop_after_the_object_is_adopted(tmp_path):
    lake = FakeLake()
    in_use(lake)
    kind = lake.t_create_type(guard.MARKER_TYPE)
    store, (marker, how) = mark_with_files(tmp_path, lake)
    assert how == "resumed" and lake.find("test-lake:" + marker) and store.marker == marker
    before = lake.events
    again = Store.open(tmp_path / "again")
    other = guard.mark_with_files(LakeClient(URL, "r", transport=lake), again)
    assert other == (marker, "adopted") and again.marker == marker and lake.events == before
    assert guard.mark_with_files(LakeClient(URL, "r", transport=lake), store) == (marker, "already") and lake.events == before
    assert len(lake.find(guard.MARKER_TYPE)) == 1 and kind["id"] in [t["id"] for t in lake.t_list_types()["types"]]


def test_already_with_other_types_but_bound_to_a_lost_mark_is_refused_with_the_names(tmp_path):
    lake = FakeLake()
    store, (marker, _) = mark_with_files(tmp_path, lake)
    lake.t_create_type("books")
    assert guard.mark_with_files(LakeClient(URL, "r", transport=lake), store) == (marker, "already")
    mark = lake.find(guard.MARKER_TYPE)[0]["id"]
    lake.t_rename(mark, "renamed")
    before = lake.events
    with pytest.raises(TestLakeRefused) as e:
        guard.mark_with_files(LakeClient(URL, "r", transport=lake), store)
    assert e.value.reason == "store_already_bound" and lake.events == before
    assert e.value.fields["mark_type"] == guard.MARKER_TYPE and e.value.fields["mark_object"] == "test-lake:" + marker
    unwritten = e.value.fields["message"]
    store.conn.execute("INSERT INTO asrt_registry_ids VALUES (?,?,?,?,?,?,?,?)", (marker, "type", "k", "x", None, 1, 1, "t"))
    with pytest.raises(TestLakeRefused) as e:
        guard.mark_with_files(LakeClient(URL, "r", transport=lake), store)
    assert e.value.fields["message"] != unwritten and "graph.sqlite" in unwritten and "MCP tool restore" in unwritten and "MCP tool rename" in unwritten and "deployment.md" in unwritten and "MCP tool rename" in e.value.fields["message"]
    assert marker not in e.value.fields["message"] and "test Lake" not in e.value.fields["message"]


@pytest.mark.parametrize("case,reason", [
    ("own", "own_types"), ("mark_and_other", "other_graph"), ("two_marks", "marker_ambiguous"), ("two_objects", "marker_ambiguous"),
    ("odd_name", "marker_ambiguous"), ("not_a_uuid", "marker_ambiguous"), ("ambiguous_before_other", "marker_ambiguous"),
])
def test_other_graphs_and_own_types_are_refused_and_nothing_is_written(tmp_path, case, reason):
    lake = FakeLake()
    in_use(lake)
    mark = lake.t_create_type(guard.MARKER_TYPE)["id"]
    uid = "0190a8c0-0000-7000-8000-000000000001"
    if case == "own":
        lake.objs.pop(mark)
        lake.t_create_type("books")
        lake.t_create_type("films")
    elif case == "mark_and_other":
        lake.t_create_object("test-lake:" + uid, mark)
        lake.t_create_type("books")
    elif case == "two_marks":
        lake.t_create_type(guard.MARKER_TYPE)
    elif case == "two_objects":
        lake.t_create_object("test-lake:" + uid, mark)
        lake.t_create_object("test-lake:" + uid[:-1] + "2", mark)
    elif case == "odd_name":
        lake.t_create_object("something", mark)
    elif case == "not_a_uuid":
        lake.t_create_object("test-lake:abc", mark)
    else:
        lake.t_create_object("something", mark)
        lake.t_create_type("books")
    before = lake.events
    store = Store.open(tmp_path / "s")
    with pytest.raises(TestLakeRefused) as e:
        guard.mark_with_files(LakeClient(URL, "r", transport=lake), store)
    assert e.value.reason == reason and e.value.exit_code == 4 and lake.events == before and store.marker is None
    assert ("2 types" in e.value.fields["message"]) == (case == "own")


def test_a_trashed_type_does_not_count_as_own(tmp_path):
    lake = FakeLake()
    lake.t_trash(lake.t_create_type("old")["id"])
    assert mark_with_files(tmp_path, lake)[1][1] == "new"


def test_a_server_with_no_graph_folder_set_up_is_another_folder_and_nothing_is_written(tmp_path):
    lake = FakeLake()
    in_use(lake)
    lake.graph_set_up = False
    before = lake.events
    store = Store.open(tmp_path / "s")
    with pytest.raises(TestLakeRefused) as e:
        guard.mark_with_files(LakeClient(URL, "r", transport=lake), store)
    assert e.value.reason == "other_folder" and lake.events == before and "generation.json" in e.value.fields["message"]
    lake.graph_set_up = True
    marked = Store.open(tmp_path / "m")
    guard.mark_with_files(LakeClient(URL, "r", transport=lake), marked)
    lake.graph_set_up = False
    with pytest.raises(TestLakeRefused) as e:                      # the row stands before the bound store's `already`
        guard.mark_with_files(LakeClient(URL, "r", transport=lake), marked)
    assert e.value.reason == "other_folder"


def test_another_answer_of_the_inbox_decides_nothing(tmp_path):
    lake = FakeLake()
    lake.t_inbox_list = lambda status=None: (_ for _ in ()).throw(LakeRefused('{"reason":"graph_busy"}', tool="inbox_list"))
    assert mark_with_files(tmp_path, lake)[1][1] == "new"


def test_the_old_form_is_as_it_was_with_words(tmp_path):
    lake = FakeLake()
    in_use(lake)
    store = Store.open(tmp_path / "s")
    with pytest.raises(TestLakeRefused) as e:
        mark_test_lake(LakeClient(URL, "r", transport=lake), store)
    assert e.value.reason == "lake_not_empty" and "--with-files" in e.value.fields["message"]
    assert not any(w in e.value.fields["message"].lower() for w in ("test lake", "test-lake"))
    empty, fresh_lake = fresh(tmp_path, "e")
    marker = mark_test_lake(LakeClient(URL, "r", transport=fresh_lake), empty)
    with pytest.raises(TestLakeRefused) as e:
        mark_test_lake(LakeClient(URL, "r", transport=fresh_lake), empty)
    assert e.value.reason == "store_already_bound" and e.value.fields["mark_object"] == "test-lake:" + marker


@pytest.mark.parametrize("url,folder,refused", [
    ("http://127.0.0.1:1/mcp", "d/graph", False), ("http://127.0.0.1:1/w/a/mcp", "d/workspaces/a/graph", False),
    ("http://127.0.0.1:1/w/a/mcp", "d/graph", True), ("http://127.0.0.1:1/w/a/mcp", "d/workspaces/b/graph", True),
    ("http://127.0.0.1:1/mcp", "d/workspaces/a/graph", True), ("http://127.0.0.1:1/w/default/mcp", "d/workspaces/a/graph", True),
    ("http://127.0.0.1:1/w/default/mcp", "d/graph", False), ("http://127.0.0.1:1/mcp", "x/workspaces/a/graph", False),
])
def test_an_address_and_a_folder_of_different_workspaces_are_refused(tmp_path, url, folder, refused):
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "workspaces.json").write_text("{}")
    if folder.startswith("x/"):
        (tmp_path / "x" / "workspaces").mkdir(parents=True)                # no `workspaces.json` beside it: not a workspace's folder
    if refused:
        with pytest.raises(TestLakeRefused) as e:
            guard.check_workspace(url, tmp_path / folder)
        assert e.value.reason == "other_workspace" and "same one" in e.value.fields["message"]
    else:
        guard.check_workspace(url, tmp_path / folder)


def test_a_link_to_another_workspaces_graph_folder_is_judged_as_typed_and_resolved(tmp_path):
    (tmp_path / "workspaces" / "b" / "graph").mkdir(parents=True)
    (tmp_path / "workspaces.json").write_text("{}")
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "workspaces" / "b" / "graph")
    guard.check_workspace("http://127.0.0.1:1/w/b/mcp", link)                    # the resolved form fits the address
    for url in ("http://127.0.0.1:1/mcp", "http://127.0.0.1:1/w/default/mcp"):
        with pytest.raises(TestLakeRefused) as e:
            guard.check_workspace(url, link)
        assert e.value.reason == "other_workspace"
    with pytest.raises(TestLakeRefused):
        guard.check_workspace("http://127.0.0.1:1/w/a/mcp", link)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["link", "workspaces", "workspaces.json"]


def test_the_words_say_where_the_folder_is(tmp_path):
    lake = FakeLake()
    lake.graph_set_up = False
    with pytest.raises(TestLakeRefused) as e:
        guard.mark_with_files(LakeClient(URL, "r", transport=lake), Store.open(tmp_path / "s"))
    assert all(w in e.value.fields["message"] for w in ("GRAPH_DATA_DIR", "<DATA_DIR>/graph", "generation.json"))
