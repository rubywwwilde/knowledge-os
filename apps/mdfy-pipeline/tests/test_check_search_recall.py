"""`scenarios/check_search_recall.py`: the derived `limit` answer and the partial mark (SPEC-068 Amendment 1, Part C step 1).

A stub stands for the MCP client and for the index file; the data is invented and no server is started.
"""
import json
import sys

import pytest

import check_search_recall as recall


def unit(uid, rank, score=0.5):
    return {"unitId": uid, "rank": rank, "score": score}


def note(cid, *units):
    return {"contentId": cid, "units": list(units)}


class StubIndex:
    TEXT = {("n3", "u3"): "the right fact"}

    def __init__(self, path):
        pass

    def meta(self):
        return {"notes": 3, "units": 5}

    def unit_text(self, cid, uid):
        return recall.fold(self.TEXT.get((cid, uid), "nothing here"))

    def indexable(self, questions_alts):
        return set(questions_alts)


def test_derive_answer_keeps_first_notes_and_renumbers_ranks():
    answer = {"notes": [note("n1", unit("u1", 1), unit("u2", 4)), note("n2", unit("u5", 2)), note("n3", unit("u3", 3))],
              "index": {"complete": True}}
    derived = recall.derive_answer(answer, 2)
    assert [n["contentId"] for n in derived["notes"]] == ["n1", "n2"]
    assert [[u["rank"] for u in n["units"]] for n in derived["notes"]] == [[1, 3], [2]]
    assert derived["index"] == {"complete": True}
    assert [u["rank"] for u in answer["notes"][0]["units"]] == [1, 4]  # the source answer is untouched


def run(tmp_path, monkeypatch, answers, derive):
    qfile = tmp_path / "q.json"
    qfile.write_text(json.dumps([{"id": f"q{i}", "text": f"question {i}", "anchor": "the right fact"} for i in range(len(answers))]))
    queue = list(answers)

    class StubMcp:
        def __init__(self, base, timeout=120):
            pass

        def start(self):
            pass

        def search(self, query, limit=50, units_per_note=3):
            return queue.pop(0)

    monkeypatch.setattr(recall, "Mcp", StubMcp)
    monkeypatch.setattr(recall, "Index", StubIndex)
    argv = ["x", "--base", "http://127.0.0.1:1", "--index", "unused", "--set", f"s={qfile}", "--out", str(tmp_path / "out")]
    if derive:
        argv += ["--derive-limit", "2"]
    monkeypatch.setattr(sys, "argv", argv)
    assert recall.main() == 0
    return json.loads((tmp_path / "out" / "recall.json").read_text())


def answer(complete):
    # the right unit is the 3rd note's: place 3 at limit 50, absent from the derived limit 2
    return {"notes": [note("n1", unit("u1", 1)), note("n2", unit("u2", 2)), note("n3", unit("u3", 3))],
            "index": {"complete": complete, "notes": 3, "units": 3}, "engines": {}}


def test_derived_place_and_no_second_call(tmp_path, monkeypatch, capsys):
    record = run(tmp_path, monkeypatch, [answer(True)], derive=True)
    row = record["questions"][0]
    assert row["place"] == 3 and row["derived_place"] is None
    assert record["derive_limit"] == 2 and record["complete"] is True and record["incomplete"] == []
    md = (tmp_path / "out" / "recall.md").read_text()
    assert "derived limit 2" in md and "PARTIAL" not in md
    assert "derived limit 2" in capsys.readouterr().out


def test_without_the_flag_nothing_is_derived(tmp_path, monkeypatch):
    record = run(tmp_path, monkeypatch, [answer(True)], derive=False)
    assert record["questions"][0]["derived_place"] is None and record["derive_limit"] is None


def test_one_incomplete_answer_marks_the_run_partial(tmp_path, monkeypatch, capsys):
    record = run(tmp_path, monkeypatch, [answer(False), answer(True)], derive=True)
    assert record["complete"] is False and record["incomplete"] == ["s/q0"]
    assert "PARTIAL" in (tmp_path / "out" / "recall.md").read_text()
    assert "(PARTIAL)" in capsys.readouterr().out


@pytest.mark.parametrize("value", ["0", "-3", "51"])
def test_derive_limit_outside_one_to_fifty_is_refused(tmp_path, monkeypatch, capsys, value):
    monkeypatch.setattr(sys, "argv", ["x", "--base", "http://127.0.0.1:1", "--index", "unused", "--set", "s=none",
                                      "--out", str(tmp_path / "out"), "--derive-limit", value])
    with pytest.raises(SystemExit) as stopped:
        recall.main()
    assert stopped.value.code != 0
    assert "--derive-limit must be from 1 to 50" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
