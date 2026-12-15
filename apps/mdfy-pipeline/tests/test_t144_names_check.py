"""T-144, SPEC-113 part 2: the door's check of the optional `names` of a submission or restart. Every malformed value is
`400 usage`, on both routes, and no row changes. Invented data."""

import json
from pathlib import Path

import pytest

from memory_os.door import DoorError
from memory_os.door_http import _names

from test_door_http import call, running

DIGEST = "a" * 64
MALFORMED = [
    "a.csv", {"a": 1}, None, 5, True,
    [f"n{i}.csv" for i in range(9)],
    [1], [None], [["a"]],
    [""], ["a/" + "x" * 1023], ["é" * 513],
    ["\ud800.csv"], ["a\x00b"], ["a\nb"], ["a\x1fb"], ["a\x7fb"], ["a\x80b"], ["a\x9fb"], ["a b"], ["a b"],
    ["/a/b.csv"], ["a/../b.csv"], ["..", ], ["."], ["a/./b.csv"], ["a/.."], ["./a"],
]


@pytest.mark.parametrize("value", MALFORMED, ids=repr)
def test_a_malformed_value_is_usage(value):
    with pytest.raises(DoorError) as caught:
        _names(value)
    assert (caught.value.status, caught.value.code) == (400, "usage")


def _fixture_names(key):
    data = json.loads((Path(__file__).parent / "fixtures" / "name_rules.json").read_text())
    return [item if isinstance(item, str) else item["unit"] * item["times"] + item["suffix"] for item in data[key]]


@pytest.mark.parametrize("name", _fixture_names("accepted"), ids=lambda n: repr(n)[:40])
def test_the_shared_fixtures_accepted_names_pass(name):
    assert _names([name]) == (name,)


@pytest.mark.parametrize("name", _fixture_names("refused"), ids=lambda n: repr(n)[:40])
def test_the_shared_fixtures_refused_names_are_usage(name):
    with pytest.raises(DoorError) as caught:
        _names([name])
    assert (caught.value.status, caught.value.code) == (400, "usage")


def test_a_good_list_passes_as_a_tuple():
    edge = "a" * 1024
    assert _names([]) == ()
    assert _names(["invest/x/dataroom.csv", "Поток 1–3.csv", edge, "..a", "a..", ".hidden/b"]) == (
        "invest/x/dataroom.csv", "Поток 1–3.csv", edge, "..a", "a..", ".hidden/b")
    assert len(_names([f"n{i}.csv" for i in range(8)])) == 8


def test_both_routes_answer_400_usage_for_every_malformed_case(tmp_path):
    with running(tmp_path) as (port, _):
        for value in MALFORMED:
            body = json.dumps({"path": "/nowhere/a.csv", "names": value})
            again = json.dumps({"names": value})
            for method, target, payload in (("POST", "/v1/notes", body), ("POST", f"/v1/notes/{DIGEST}/again", again)):
                status, result = call(port, method, target, body=payload.encode("ascii"),
                                      Content_Type="application/json")
                assert (status, result["errors"][0]["code"]) == (400, "usage"), (target, value)


def test_a_good_list_is_not_refused_as_usage(tmp_path):
    with running(tmp_path) as (port, _):
        status, result = call(port, "POST", f"/v1/notes/{DIGEST}/again", body=json.dumps({"names": ["a/b.csv"]}).encode(),
                              Content_Type="application/json")
        assert status != 400, result
