"""SPEC-068 Amendment 2, AC-22 and AC-23: the search log names each returned unit's note (`QUERY_UNITS`) and the answer log
names the passages it holds (`ANSWER_PASSAGES`), in one entry form that never drops a line. Invented notes only."""

from __future__ import annotations

import hashlib
import re

import pytest

from kos_search import rank as rank_module
from kos_search.cut import cut_note
from kos_search.embed import VectorEngine
from kos_search.rank import UNITS_LOGGED, log_entry, search
from kos_search.rerank import Reranker
from kos_search.store import Index
from support import content_id, note_id, plain_note

OP = "00000000-0000-0000-0000-0000000000b2"
ENTRY = re.compile(r"(?:sha256:[0-9a-f]{64}|-):(?:[A-Za-z0-9][A-Za-z0-9._-]{0,63}|~[0-9a-f]{16})")
LINE_LIMIT = 4096
QUERY = "lantern harbour"


@pytest.fixture
def index(tmp_path):
    made = Index(tmp_path / "idx").open()
    yield made
    made.close()


def put(index, name: str, raw: bytes, rename: str | None = None) -> str:
    cut = cut_note(raw)
    if rename:
        cut.units[0].unit_id = rename
    cid = content_id(name)
    index.replace_note(cid, note_id(raw), 1, len(raw), cut)
    return cid


def ask(index, limit: int, per: int, query: str = QUERY) -> dict:
    return search(index, VectorEngine(index, None), {"query": query, "versions": "all", "limit": limit, "units_per_note": per}, OP,
                  Reranker())


def lines_of(err: str, block: str) -> list[str]:
    return [line for line in err.splitlines() if f"[{block}]" in line]


def pairs(line: str) -> dict[str, str]:
    return dict(re.findall(r"(\w+)=(\S+)", line.split("] ", 1)[-1]))


def returned(answer: dict) -> list[str]:
    units = sorted((u["rank"], f"{n['contentId']}:{u['unitId']}") for n in answer["notes"] for u in n["units"])
    return [entry for _, entry in units]


# -- the entry form -----------------------------------------------------------------------------------------------------------


def test_an_entry_is_kept_in_form_and_otherwise_replaced_by_a_dash_or_the_hash_of_the_unit_id():
    cid = "sha256:" + "ab" * 32
    assert log_entry(cid, "mdfy-v3-0-f3") == f"{cid}:mdfy-v3-0-f3"
    assert log_entry(cid, "a" * 64) == f"{cid}:{'a' * 64}"
    for bad in ("sha256:" + "AB" * 32, "sha256:" + "ab" * 31, "md5:" + "ab" * 32, "", None, 7):
        assert log_entry(bad, "u1") == "-:u1"
    for bad in ("a" * 65, "", "_x", "-x", ".x", "csv.cИмя-Цена.r1-2", "two words", "x=y", "a,b", "~abc", "line\nbreak"):
        entry = log_entry(cid, bad)
        assert entry == f"{cid}:~{hashlib.sha256(bad.encode()).hexdigest()[:16]}", bad
    assert log_entry(cid, None) == f"{cid}:~{hashlib.sha256(b'').hexdigest()[:16]}"
    assert all(ENTRY.fullmatch(log_entry(cid, unit)) for unit in ("u1", "Ж", "x" * 99))
    assert len(log_entry(cid, "x" * 99)) <= 136 and len(log_entry(cid, "x" * 64)) == 136


# -- AC-22 --------------------------------------------------------------------------------------------------------------------


def test_two_units_with_one_id_are_told_apart_by_their_notes_and_the_lines_follow_the_answer(index, capsys):
    a = put(index, "a", plain_note("text", "# One\n\nlantern harbour dock\n"), rename="mdfy-v3-0-f3")
    b = put(index, "b", plain_note("text", "# One\n\nlantern harbour pier\n"), rename="mdfy-v3-0-f3")
    capsys.readouterr()
    answer = ask(index, 20, 3)
    err = capsys.readouterr().err
    assert {n["contentId"] for n in answer["notes"]} == {a, b}
    assert [u["unitId"] for n in answer["notes"] for u in n["units"]] == ["mdfy-v3-0-f3", "mdfy-v3-0-f3"]
    done = lines_of(err, "QUERY_ANSWERED")
    (units,) = lines_of(err, "QUERY_UNITS")
    assert err.splitlines().index(units) == err.splitlines().index(done[0]) + 1
    fields = pairs(units)
    assert fields["operation_id"] == OP and (fields["part"], fields["parts"]) == ("1", "1")
    assert fields["result_units"].split(",") == returned(answer)
    assert len(set(fields["result_units"].split(","))) == 2 and pairs(done[0])["units"] == "2"
    assert pairs(done[0])["operation_id"] == OP


def test_a_long_search_names_its_first_sixty_units_in_three_lines_while_units_gives_the_total(index, capsys, monkeypatch):
    monkeypatch.setattr(rank_module, "ENGINE_DEPTH", 200)     # each engine reaches 50 units: a wider depth returns more than 60
    for k in range(20):
        put(index, f"n{k}", plain_note("text", "".join(f"# S{j}\n\nlantern harbour {k} part {j}\n\n" for j in range(5))))
    capsys.readouterr()
    answer = ask(index, 20, 10)
    err = capsys.readouterr().err
    every = returned(answer)
    total = int(pairs(lines_of(err, "QUERY_ANSWERED")[0])["units"])
    assert total == len(every) > UNITS_LOGGED == 60
    found = [pairs(line) for line in lines_of(err, "QUERY_UNITS")]
    assert [(f["part"], f["parts"]) for f in found] == [("1", "3"), ("2", "3"), ("3", "3")]
    assert [len(f["result_units"].split(",")) for f in found] == [24, 24, 12]
    assert [e for f in found for e in f["result_units"].split(",")] == every[:60]
    assert {f["operation_id"] for f in found} == {OP}
    assert all(len(line) <= LINE_LIMIT for line in err.splitlines())


def test_a_unit_id_that_holds_a_header_is_written_as_its_hash_and_no_word_of_the_note_or_query_is_logged(index, capsys):
    cid = put(index, "sheet", plain_note("csv", "| # | Имя | Цена |\n|---|---|---|\n| 1 | lantern harbour | 5 |\n| 2 | second row | 6 |\n"))
    capsys.readouterr()
    answer = ask(index, 20, 3)
    err = capsys.readouterr().err
    (unit,) = [u for n in answer["notes"] for u in n["units"]]
    assert unit["unitId"] == "csv.cИмя-Цена.r1-2"
    (line,) = lines_of(err, "QUERY_UNITS")
    assert pairs(line)["result_units"] == f"{cid}:~{hashlib.sha256(unit['unitId'].encode()).hexdigest()[:16]}"
    for word in ("Имя", "Цена", "lantern", "harbour", "second"):
        assert word not in err, word


def test_a_search_that_finds_nothing_writes_no_units_line(index, capsys):
    put(index, "a", plain_note("text", "# One\n\nlantern harbour dock\n"))
    capsys.readouterr()
    answer = ask(index, 20, 3, query="zebra")
    err = capsys.readouterr().err
    assert answer["notes"] == [] and lines_of(err, "QUERY_ANSWERED") and not lines_of(err, "QUERY_UNITS")
