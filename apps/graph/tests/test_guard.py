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
