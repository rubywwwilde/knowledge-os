"""SPEC-068: the reranker chooses among the same passages whatever the limit (AC-1 to AC-4 and AC-9), on the invented stand
of `record_rank_answers.py`, whose record of the answers at `5d67fce` is `fixtures/rank_5d67fce.json`."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import pytest

from kos_search.cut import cut_note
from kos_search.embed import VectorEngine
from kos_search.rerank import Reranked, Reranker
from kos_search.store import Index
from record_rank_answers import (FIXTURE_NAME, LIMITS, QUERY, TARGET, WIDE_LIMITS, WIDE_NOTES, ask, build, build_wide, note_name,
                                 score)
from test_providers import OP, put, rig, stub, until  # noqa: F401  (fixtures)
from support import content_id, note_id, plain_note
from kos_search.rank import search

FIXTURES_DIR = Path(__file__).parent / "fixtures"
RECORD = json.loads((FIXTURES_DIR / FIXTURE_NAME).read_text())
WIDE = json.loads((FIXTURES_DIR / FIXTURE_NAME.replace("rank_", "rank_wide_")).read_text())
HEX = re.compile(r"[0-9a-f]{64}")


@pytest.fixture
def plain(tmp_path):
    index = Index(tmp_path / "plain").open()
    ids = build(index)
    yield index, VectorEngine(index, None), ids
    index.close()


def answered(err: str) -> list[dict[str, str]]:
    return [dict(re.findall(r"(\w+)=(\S+)", line)) for line in err.splitlines() if "QUERY_ANSWERED" in line]


def view(answer: dict) -> list[tuple[str, list[tuple]]]:
    return [(n["contentId"], [(u["unitId"], u["score"], u.get("relevance")) for u in n["units"]]) for n in answer["notes"]]


def ranks(answer: dict) -> list[int]:
    return sorted(u["rank"] for n in answer["notes"] for u in n["units"])


def query_calls(err: str) -> list[int]:
    """The documents of each rerank call a query made: the first attempt of each `PROVIDER_CALL`, so a hedge never counts twice."""
    return [int(dict(re.findall(r"(\w+)=(\S+)", line))["documents"]) for line in err.splitlines()
            if "PROVIDER_CALL" in line and "job=rerank" in line and "purpose=query" in line and " attempt=1 " in line]


def rerank_requests(stub) -> list[list[str]]:
    return [r["body"]["documents"] for r in stub.of("/rerank") if r["body"].get("query") != "probe"]


def ready_rig(rig, stub, builder=build):
    stub.score_fn = score
    r = rig(embed=False)
    ids = builder(r.index)
    until(lambda: r.reranker.state == "ready")
    return r, ids


def candidates_of(plain_answer: dict) -> list[tuple[str, str]]:
    units = sorted((u["rank"], n["contentId"], u["unitId"]) for n in plain_answer["notes"] for u in n["units"])
    return [(cid, uid) for _, cid, uid in units[:20]]


# -- AC-1 and AC-9 ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("per", [3, 1])
def test_a_smaller_limit_gives_the_first_notes_of_a_larger_answer_with_a_fixed_reranker(rig, stub, capsys, per):
    r, ids = ready_rig(rig, stub)
    nothing = ask(r.index, r.vectors, Reranker(), 50, per)
    # Amendment 1, AC-1 and AC-9: on this fixture every window note already has a unit among the first 20 units of the fused order, so nothing is added and the candidates are those, whatever `units_per_note`; the
    # list is read from the answer at `units_per_note` 10 with no rerank job, exact while no note holds more than 9 of them
    wide = ask(r.index, r.vectors, Reranker(), 50, 10)
    order = candidates_of(wide)
    assert len(order) == 20 and max(Counter(cid for cid, _ in order).values()) <= 9
    assert len({cid for cid, _ in order}) > 8                                     # the candidates span more than 8 notes
    target = ids[note_name(TARGET)]
    assert [n["contentId"] for n in nothing["notes"]].index(target) >= 2           # fused order alone puts it third or lower
    reference = ask(r.index, r.vectors, r.reranker, 50, 10)                        # the candidates' scores, at units_per_note 10
    scored = {(n["contentId"], u["unitId"]): u["relevance"] for n in reference["notes"] for u in n["units"] if "relevance" in u}
    assert list(scored) and set(scored) == set(order)
    capsys.readouterr()
    answers = {limit: search(r.index, r.vectors, {"query": QUERY, "versions": "all", "limit": limit, "units_per_note": per}, OP,
                             r.reranker) for limit in (*range(1, 9), 20, 50)}
    err = capsys.readouterr().err
    lines = answered(err)
    for limit, answer in answers.items():
        assert answer["engines"]["reranker"] == "used", limit
        assert ranks(answer) == list(range(1, len(ranks(answer)) + 1))
        assert answer["notes"][0]["contentId"] == target                           # the top-scored passage's note leads, at 1 too
        assert len(answer["notes"]) == min(limit, 14)
    for small in answers:
        for large in answers:
            if small < large:
                assert view(answers[small]) == view(answers[large])[:small], (small, large)
    sent = rerank_requests(stub)
    assert all(docs == sent[0] and len(docs) <= 20 for docs in sent)       # a hedge may repeat a request, never change it
    assert query_calls(err) == [len(order)] * len(answers)                  # one call of the candidates per query
    assert len(lines) == len(answers)
    assert len({(l["rerank_documents"], l["rerank_digest"], l["rerank_score_digest"]) for l in lines}) == 1
    assert all(l["reranker"] == "used" for l in lines)
    # AC-9: the digests are recomputable from the candidate list and the relevance of the reranked answer at limit 50
    first = lines[0]
    relevance = scored
    assert first["rerank_documents"] == str(len(order)) == str(len(sent[0]))
    assert first["rerank_digest"] == hashlib.sha256("".join(f"{c}:{u}\n" for c, u in order).encode()).hexdigest()
    assert first["rerank_score_digest"] == hashlib.sha256("".join(f"{relevance[key]:.6f}\n" for key in order).encode()).hexdigest()
    assert HEX.fullmatch(first["rerank_digest"]) and HEX.fullmatch(first["rerank_score_digest"])
    assert [int(l["reranked"]) for l in lines] == [sum("relevance" in u for n in a["notes"] for u in n["units"])
                                                   for a in answers.values()]
    if per == 3:                                                            # no note holds more than 3: every candidate is kept
        assert int(lines[-1]["reranked"]) == len(order)
    assert not any(word in err for word in (*QUERY.split(), "starfish", "mark", "filler"))       # no query or note text is logged


def test_relevance_is_on_exactly_the_returned_candidates(rig, stub):
    r, _ = ready_rig(rig, stub)
    big = search(r.index, r.vectors, {"query": QUERY, "versions": "all", "limit": 50, "units_per_note": 3}, OP, r.reranker)
    scored = {(n["contentId"], u["unitId"]) for n in big["notes"] for u in n["units"] if "relevance" in u}
    assert len(scored) == 20
    small = search(r.index, r.vectors, {"query": QUERY, "versions": "all", "limit": 2, "units_per_note": 3}, OP, r.reranker)
    returned = {(n["contentId"], u["unitId"]) for n in small["notes"] for u in n["units"]}
    with_relevance = {(n["contentId"], u["unitId"]) for n in small["notes"] for u in n["units"] if "relevance" in u}
    assert with_relevance == returned & scored and 0 < len(with_relevance) < 20
    outside = scored - returned
    assert outside and not {cid for cid, _ in outside} & {n["contentId"] for n in small["notes"]}   # dropped, not carried along


# -- AC-2 and AC-3 ------------------------------------------------------------------------------------------------------


def same_as_record(recorded: dict, got: dict, reranker: str | None) -> None:
    assert [n["contentId"] for n in got["notes"]] == [n["contentId"] for n in recorded["notes"]]
    assert view(got) == [(n["contentId"], [(u["unitId"], u["score"], u.get("relevance")) for u in n["units"]])
                         for n in recorded["notes"]]
    assert [[u["rank"] for u in n["units"]] for n in got["notes"]] == [[u["rank"] for u in n["units"]] for n in recorded["notes"]]
    assert [[(u["matched"], u["via"]) for u in n["units"]] for n in got["notes"]] == \
           [[(u["matched"], u["via"]) for u in n["units"]] for n in recorded["notes"]]
    assert {k: v for k, v in got["engines"].items() if k != "reranker"} == {k: v for k, v in recorded["engines"].items()
                                                                          if k != "reranker"}
    if reranker:
        assert got["engines"]["reranker"] == (reranker if recorded["engines"]["reranker"] == "not_needed"
                                              else recorded["engines"]["reranker"])
    assert all("relevance" not in u for n in got["notes"] for u in n["units"]) or reranker is None


def test_without_the_reranker_the_answers_are_those_recorded_at_5d67fce(plain, capsys):
    index, vectors, _ = plain
    capsys.readouterr()
    got = {}
    for key, recorded in RECORD["no_job"].items():
        limit, per = (int(part.split("=")[1]) for part in key.split(","))
        got[key] = ask(index, vectors, Reranker(), limit, per)
        same_as_record(recorded, got[key], "not_configured")
    lines = answered(capsys.readouterr().err)
    assert len(lines) == len(got)
    assert all((l["reranker"], l["reranked"], l["rerank_documents"], l["rerank_digest"], l["rerank_score_digest"]) ==
               ("not_configured", "0", "0", "-", "-") for l in lines)
    for per in (3, 1):
        full = view(got[f"limit=20,per={per}"])
        for limit in LIMITS:
            assert view(got[f"limit={limit},per={per}"]) == full[:limit]


def test_with_a_provider_that_answers_500_the_order_is_the_recorded_one_and_the_state_is_unavailable(rig, stub, capsys):
    stub.score_fn = score
    r = rig(embed=False)
    build(r.index)
    until(lambda: r.reranker.state == "ready")
    stub.mode = {"status": 500}
    capsys.readouterr()
    for index_, (key, recorded) in enumerate(RECORD["stub_500"].items()):
        limit, per = (int(part.split("=")[1]) for part in key.split(","))
        got = ask(r.index, r.vectors, r.reranker, limit, per)
        same_as_record(recorded, got, "unavailable")
        assert got["engines"]["reranker"] == "unavailable"
        if index_ == 0:
            first = answered(capsys.readouterr().err)
    assert len(first) == 1 and first[0]["reranker"] == "unavailable" and HEX.fullmatch(first[0]["rerank_digest"])
    assert first[0]["rerank_score_digest"] == "-" and first[0]["rerank_documents"] == str(len(rerank_requests(stub)[0]))
    # a query inside the cool-down: no request, nothing counted
    capsys.readouterr()
    before = len(rerank_requests(stub))
    ask(r.index, r.vectors, r.reranker, 2, 3)
    line = answered(capsys.readouterr().err)[0]
    assert line["reranker"] == "unavailable" and (line["rerank_documents"], line["rerank_digest"], line["rerank_score_digest"]) == ("0", "-", "-")
    assert len(rerank_requests(stub)) == before


# -- AC-4 -----------------------------------------------------------------------------------------------------------------


def test_fewer_than_two_candidates_need_no_reranker_and_two_or_more_do_at_limit_one(rig, stub, capsys):
    r = rig(embed=False)
    put(r.index, "only", plain_note("text", "# Only\n\nA single zebrawort unit."))
    until(lambda: r.reranker.state == "ready")
    capsys.readouterr()
    got = r.ask("zebrawort", limit=1, units_per_note=1)
    line = answered(capsys.readouterr().err)[0]
    assert got["engines"]["reranker"] == "not_needed" and "relevance" not in json.dumps(got) and not rerank_requests(stub)
    assert (line["reranker"], line["rerank_documents"], line["rerank_digest"]) == ("not_needed", "0", "-")
    put(r.index, "two", plain_note("text", "# Other\n\nAnother zebrawort unit, in a second note."))
    got = r.ask("zebrawort", limit=1, units_per_note=1)
    err = capsys.readouterr().err
    line = answered(err)[0]
    assert got["engines"]["reranker"] == "used" and query_calls(err) == [2] and {len(d) for d in rerank_requests(stub)} == {2}
    assert [("relevance" in u) for n in got["notes"] for u in n["units"]] == [True]
    assert (line["reranker"], line["rerank_documents"], line["reranked"]) == ("used", "2", "1")


def test_two_candidates_without_a_job_say_not_configured_and_carry_no_relevance(rig, stub, capsys):
    r = rig(embed=False, rerank=False)
    put(r.index, "one", plain_note("text", "# Only\n\nA single zebrawort unit."))
    put(r.index, "two", plain_note("text", "# Other\n\nAnother zebrawort unit, in a second note."))
    capsys.readouterr()
    got = r.ask("zebrawort", limit=1, units_per_note=1)
    line = answered(capsys.readouterr().err)[0]
    assert got["engines"]["reranker"] == "not_configured" and "relevance" not in json.dumps(got)
    assert (line["reranker"], line["rerank_documents"]) == ("not_configured", "0")


def test_a_note_without_a_row_is_left_out_before_the_limit_counts(plain):
    index, vectors, ids = plain
    full = ask(index, vectors, Reranker(), 3, 3)
    gone = full["notes"][0]["contentId"]
    real = index.note_rows
    index.note_rows = lambda content_ids: {cid: row for cid, row in real(content_ids).items() if cid != gone}
    got = ask(index, vectors, Reranker(), 3, 3)
    assert len(got["notes"]) == 3 and gone not in {n["contentId"] for n in got["notes"]}
    assert [n["contentId"] for n in got["notes"]] == [n["contentId"] for n in ask(index, vectors, Reranker(), 4, 3)["notes"]][:3]


# -- AC-12: the reranked answer changes only where the candidates change (it replaces AC-3's two tests) ---------------------


def first_twenty(index, vectors, per: int) -> list[tuple[str, str]]:
    """The first 20 units of the answer order with no rerank job, at `limit` 50: the capped fused order at `per`."""
    return candidates_of(ask(index, vectors, Reranker(), 50, per))


def digest_of(units: list[tuple[str, str]]) -> str:
    return hashlib.sha256("".join(f"{c}:{u}\n" for c, u in units).encode()).hexdigest()


def expected_candidates(index, vectors, per: int, query: str = QUERY) -> tuple[list[tuple[str, str]], int, list[tuple[str, str]]]:
    """SPEC-068 Amendment 4, step 7, computed from answers with no rerank job: the fused first 20, then the added units (each
    window note's best unit not among them, the first 10 in fused order); the window notes are those of the first 20 units of
    the capped fused order (limit 50, `per`); each one's best unit and the fused order come from `units_per_note` 10, exact
    while no note holds more than 9 of the fused first 20. Returns the candidates in fused order, the number of added units
    (the `rerank_reserved` of the call) and the fused order."""
    def listing(units_per_note: int) -> list[tuple[str, str]]:
        answer = search(index, vectors, {"query": query, "versions": "all", "limit": 50, "units_per_note": units_per_note}, OP, Reranker())
        return [(cid, uid) for _, cid, uid in sorted((u["rank"], n["contentId"], u["unitId"]) for n in answer["notes"] for u in n["units"])]
    fused, window = listing(10), {cid for cid, _ in listing(per)[:20]}
    first = fused[:20]
    assert max(Counter(cid for cid, _ in first).values()) <= 9
    assert not any(uid.startswith("mdfy-v3-") for _, uid in fused)               # the last-slot rule cannot fire
    best, seen = [], set()
    for key in fused:
        if key[0] in window and key[0] not in seen:
            seen.add(key[0])
            best.append(key)
    added = [key for key in best if key not in set(first)][:10]
    keep = set(first) | set(added)
    return [key for key in fused if key in keep], len(added), fused


@pytest.mark.parametrize("builder, record", [(build, RECORD), (build_wide, WIDE)], ids=["stand", "wide"])
def test_a_recorded_reranked_answer_stands_where_the_candidates_are_the_same_and_changes_where_they_are_not(
        rig, stub, capsys, builder, record):
    r, _ = ready_rig(rig, stub, builder)
    same, changed, line_documents = set(), set(), {}
    for key, recorded in record["stub_scores"].items():
        limit, per = (int(part.split("=")[1]) for part in key.split(","))
        chosen, outside, _ = expected_candidates(r.index, r.vectors, per)       # step 7 (Amendment 4)
        capped = first_twenty(r.index, r.vectors, per)
        capsys.readouterr()
        got = ask(r.index, r.vectors, r.reranker, limit, per)
        line = answered(capsys.readouterr().err)[0]
        assert line["rerank_digest"] == digest_of(chosen) and line["rerank_reserved"] == str(outside), key
        if chosen == capped:
            same.add(key)
            assert got == recorded, key
            assert line["beyond_cap"] == "0", key
        else:
            changed.add(key)
            line_documents[key] = int(line["rerank_documents"])
            assert digest_of(chosen) != digest_of(capped) and len(chosen) == 20 + outside, key
    # the keys, named: under step 7 (Amendment 4) the wide stand's keys at `per=1` send the fused first 20 and 10 added units,
    # 30 documents, a candidate list that is not the capped first 20; every other key gives the recorded answer
    assert changed == (set() if builder is build else {"limit=20,per=1", "limit=50,per=1"})
    assert all(line_documents[key] == 30 for key in changed)
    assert same | changed == set(record["stub_scores"])


SCORES_B = {"m00": 0.10, "m01": 0.20, "m02": 0.30, "m10": 0.95, "m11": 0.15, "m12": 0.25, "m20": 0.60, "m21": 0.70, "m22": 0.05,
            "m30": 0.40, "m31": 0.50, "m32": 0.35}
# By relevance the units go m10 .95, m21 .70, m20 .60, m31 .50, m30 .40, m32 .35, m02 .30, m12 .25, m01 .20, m11 .15, m00 .10,
# m22 .05, so the notes come in the order 1, 2, 3, 0 (the order of their first unit), though note 0 leads the fused order.
EXPECTED_B = [(1, [("m10", 0.95), ("m12", 0.25), ("m11", 0.15)]), (2, [("m21", 0.70), ("m20", 0.60), ("m22", 0.05)]),
              (3, [("m31", 0.50), ("m30", 0.40), ("m32", 0.35)]), (0, [("m02", 0.30), ("m01", 0.20), ("m00", 0.10)])]


def feather(index, vectors, reranker, limit: int, per: int) -> dict:
    return search(index, vectors, {"query": "quillfeather", "versions": "all", "limit": limit, "units_per_note": per}, OP, reranker)


def put_notes(index, bodies: dict[str, str]) -> dict[str, str]:
    ids = {}
    for name, body in bodies.items():
        raw = plain_note("text", body)
        cid = content_id(name)
        index.replace_note(cid, note_id(raw), 1, len(raw), cut_note(raw))
        ids[name] = cid
    return ids


def test_a_hand_written_reranked_answer_is_what_the_search_returns_at_every_limit(rig, stub, capsys):
    stub.score_fn = lambda query, document: next((value for mark, value in SCORES_B.items() if mark in document), 0.5)   # 0.5: the probe
    r = rig(embed=False)
    # note k holds three sections that reach the query; the lower k, the more often the query's word, so the fused order is
    # note 0, 1, 2, 3 and the scores above reverse it
    ids = put_notes(r.index, {f"quill-{k}": "".join(f"# S{k}{j}\n\n{' '.join(['quillfeather'] * (12 - 3 * k - j))} m{k}{j}\n\n"
                                                    for j in range(3)) for k in range(4)})
    until(lambda: r.reranker.state == "ready")
    fused = feather(r.index, r.vectors, Reranker(), 20, 3)
    assert [n["contentId"] for n in fused["notes"]] == [ids[f"quill-{k}"] for k in range(4)]
    for limit in (2, 8, 20):
        capsys.readouterr()
        got = search(r.index, r.vectors, {"query": "quillfeather", "versions": "all", "limit": limit, "units_per_note": 3}, OP,
                     r.reranker)
        line = answered(capsys.readouterr().err)[0]
        assert got["engines"]["reranker"] == "used" and line["beyond_cap"] == "0" and line["rerank_documents"] == "12"
        mark = lambda unit: next(m for m in SCORES_B if m in unit["text"])
        assert [(n["contentId"], [(mark(u), u["relevance"]) for u in n["units"]]) for n in got["notes"]] == \
               [(ids[f"quill-{k}"], units) for k, units in EXPECTED_B][:limit]
        assert ranks(got) == list(range(1, 3 * len(got["notes"]) + 1))


# -- AC-11: a passage beyond the per-note cap reaches the reranker and can lead its note ------------------------------------


@pytest.mark.parametrize("per", [3, 1])
def test_a_passage_beyond_the_cap_reaches_the_reranker_and_leads_its_note(rig, stub, capsys, per):
    stub.score_fn = score                                    # "starfish" has the highest score; the rest a function of the text
    r = rig(embed=False)
    # the big note: six sections, the query's word fewer times in each, the starfish one the last of them; three other notes
    big = "".join(f"# Part {j}\n\n{' '.join(['quillfeather'] * (12 - 2 * j))}{' starfish' if j == 5 else ''} part{j}\n\n" for j in range(6))
    bodies = {"quill-big": big} | {f"quill-small-{k}": f"# Small {k}\n\n{' '.join(['quillfeather'] * (6 - k))} small{k}\n\n"
                                   f"# Other {k}\n\nquillfeather once other{k}\n" for k in range(3)}
    ids = put_notes(r.index, bodies)
    until(lambda: r.reranker.state == "ready")
    wide = feather(r.index, r.vectors, Reranker(), 50, 10)
    order = candidates_of(wide)
    assert len(order) <= 20 and len(order) == sum(len(n["units"]) for n in wide["notes"]) and len(order) > 6
    big_units = [(u["rank"], u["unitId"], u["text"]) for n in wide["notes"] if n["contentId"] == ids["quill-big"] for u in n["units"]]
    assert len(big_units) >= 5
    target = next(i for i, (_, _, text) in enumerate(sorted(big_units)) if "starfish" in text)
    assert target >= 3                                       # the fourth or later of its note by fused score
    target_key = (ids["quill-big"], sorted(big_units)[target][1])
    answers, lines = {}, {}
    for limit in (1, 8, 20):
        capsys.readouterr()
        answers[limit] = search(r.index, r.vectors, {"query": "quillfeather", "versions": "all", "limit": limit,
                                                      "units_per_note": per}, OP, r.reranker)
        lines[limit] = answered(capsys.readouterr().err)[0]
    for limit, answer in answers.items():
        first = answer["notes"][0]
        assert first["contentId"] == ids["quill-big"] and first["units"][0]["unitId"] == target_key[1]
        assert first["units"][0]["rank"] == 1 and len(first["units"]) <= per
        assert all(len(n["units"]) <= per for n in answer["notes"])
        returned = {(n["contentId"], u["unitId"]) for n in answer["notes"] for u in n["units"]}
        assert {(n["contentId"], u["unitId"]) for n in answer["notes"] for u in n["units"] if "relevance" in u} == returned & set(order)
        assert (lines[limit]["reranker"], lines[limit]["rerank_documents"]) == ("used", str(len(order)))
        assert int(lines[limit]["beyond_cap"]) >= 1
        assert lines[limit]["rerank_notes"] == str(len({cid for cid, _ in order}))
        assert view(answer) == view(answers[20])[:limit]
    sent = rerank_requests(stub)
    assert all(docs == sent[0] and len(docs) <= 20 for docs in sent)
    assert any("starfish" in doc for doc in sent[0])


def test_the_rerank_request_holds_the_same_documents_at_both_units_per_note(rig, stub):
    stub.score_fn = score
    r = rig(embed=False)
    big = "".join(f"# Part {j}\n\n{' '.join(['quillfeather'] * (12 - 2 * j))} part{j}\n\n" for j in range(6))
    put_notes(r.index, {"quill-big": big, "quill-small": "# Small\n\nquillfeather small\n\n# Other\n\nquillfeather once other\n"})
    until(lambda: r.reranker.state == "ready")
    sent = {}
    for per in (3, 1):
        before = len(rerank_requests(stub))
        search(r.index, r.vectors, {"query": "quillfeather", "versions": "all", "limit": 5, "units_per_note": per}, OP, r.reranker)
        calls = rerank_requests(stub)[before:]
        assert len(calls) == 1
        sent[per] = calls[0]
    assert len(sent[3]) >= 2 and sent[3] == sent[1]


def test_on_more_than_twenty_notes_the_answers_without_a_reranker_are_the_recorded_ones(tmp_path):
    index = Index(tmp_path / "wide").open()
    try:
        build_wide(index)
        vectors = VectorEngine(index, None)
        for key, recorded in WIDE["no_job"].items():
            limit, per = (int(part.split("=")[1]) for part in key.split(","))
            same_as_record(recorded, ask(index, vectors, Reranker(), limit, per), "not_configured")
    finally:
        index.close()


# -- a call that does not give scores ---------------------------------------------------------------------------------------


def fused_view(r, **body):
    return view(search(r.index, r.vectors, {"query": QUERY, "versions": "all", **body}, OP, Reranker()))


def test_a_rerank_past_its_deadline_says_timed_out_and_leaves_the_capped_fused_order(rig, stub, capsys):
    r, _ = ready_rig(rig, stub)
    stub.mode = {"hang": 5}
    capsys.readouterr()
    got = search(r.index, r.vectors, {"query": QUERY, "versions": "all", "limit": 4, "units_per_note": 3}, OP, r.reranker)
    err = capsys.readouterr().err
    line = answered(err)[0]
    assert got["engines"]["reranker"] == "timed_out" and "relevance" not in json.dumps(got)
    assert view(got) == fused_view(r, limit=4, units_per_note=3)
    assert (line["rerank_documents"], line["rerank_score_digest"], line["reranked"]) == ("20", "-", "0")
    assert HEX.fullmatch(line["rerank_digest"]) and query_calls(err) == [20]


def test_code_that_raises_before_any_request_reports_no_call(rig, stub, capsys):
    r, _ = ready_rig(rig, stub)

    def boom(*args, **kwargs):
        raise RuntimeError("invented failure")

    r.reranker.rerank = boom
    capsys.readouterr()
    got = search(r.index, r.vectors, {"query": QUERY, "versions": "all", "limit": 4, "units_per_note": 3}, OP, r.reranker)
    err = capsys.readouterr().err
    line = answered(err)[0]
    assert got["engines"]["reranker"] == "failed" and view(got) == fused_view(r, limit=4, units_per_note=3)
    assert (line["rerank_documents"], line["rerank_digest"], line["rerank_score_digest"], line["rerank_requests"]) == ("0", "-", "-", "0")
    assert err.count("QUERY_FAILED") == 1 and "invented failure" not in err


def test_fewer_scores_than_candidates_is_a_bad_answer_not_a_lost_query(rig, stub, capsys):
    r, _ = ready_rig(rig, stub)
    r.reranker.rerank = lambda query, documents, operation_id: Reranked(scores=[0.5] * (len(documents) - 1), ms=3, requests=1)
    capsys.readouterr()
    got = search(r.index, r.vectors, {"query": QUERY, "versions": "all", "limit": 4, "units_per_note": 3}, OP, r.reranker)
    err = capsys.readouterr().err
    line = answered(err)[0]
    assert got["engines"]["reranker"] == "failed" and "relevance" not in json.dumps(got)
    assert view(got) == fused_view(r, limit=4, units_per_note=3)
    assert "QUERY_FAILED" not in err                                   # no exception: the answer is judged, not raised
    assert (line["rerank_documents"], line["rerank_score_digest"], line["rerank_requests"], line["reranked"]) == ("20", "-", "1", "0")
    assert HEX.fullmatch(line["rerank_digest"])
