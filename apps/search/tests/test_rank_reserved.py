"""SPEC-068 Amendments 3 and 4 (T-143): the reranker's candidates are the fused first 20 and, on top, the best unit of every note
the capped ranking reached that is not among them, at most 10 more (AC-27 to AC-29, AC-34, AC-35), and the log counts the
units added (AC-30). Invented text only."""

from __future__ import annotations

import pytest

from kos_search.cut import cut_note
from kos_search.rerank import Reranker
from kos_search.rank import search
from record_rank_answers import build, build_wide
from support import plain_note
from test_providers import OP, put, rig, stub, until  # noqa: F401  (fixtures)
from test_rank_limit import (answered, candidates_of, digest_of, expected_candidates, feather, put_notes, ready_rig, rerank_requests,
                             view)

Q = "quillfeather"
SCORES = {"bmark": 0.99, "xmarka": 0.95, "xmarkb": 0.90, "lmark": 0.85}


def score_fn(query: str, document: str) -> float:
    """A fixed score per document text: the marked passages high, the rest a function of the text (the probe, 0.1 to 0.15)."""
    for mark, value in SCORES.items():
        if mark in document:
            return value
    return 0.10 + (sum(map(ord, document)) % 50) / 1000.0


def heavy_and_lone() -> dict[str, str]:
    """Five heavy notes of five sections each, the query's word fewer times in each later section (B is heavy-0's 4th section,
    the best passage of its note by the stub's score), and a lone note of one reached unit L."""
    out = {}
    for k in range(5):
        sections = []
        for j in range(5):
            mark = "bmark" if (k == 0 and j == 3) else ("xmarka" if (k == 1 and j == 0) else ("xmarkb" if (k == 2 and j == 0) else f"h{k}{j}"))
            sections.append(f"# H{k}{j}\n\n{' '.join([Q] * (30 - 2 * k - 3 * j))} {mark}\n\n")
        out[f"heavy-{k}"] = "".join(sections)
    out["lone"] = f"# Lone\n\n{' '.join([Q] * 4)} lmark\n\n"
    return out


def flat(answer: dict) -> list[tuple]:
    return sorted((u["rank"], n["contentId"], u["unitId"], u["text"], u.get("relevance")) for n in answer["notes"] for u in n["units"])


# -- AC-27 ---------------------------------------------------------------------------------------------------------------


def test_a_notes_only_unit_that_the_capped_ranking_reached_stays_a_candidate_beside_a_unit_beyond_the_cap(rig, stub, capsys):
    stub.score_fn = score_fn
    r = rig(embed=False)
    put_notes(r.index, heavy_and_lone())
    until(lambda: r.reranker.state == "ready")
    # the conditions, from answers with no rerank job
    fused = [(c, u) for _, c, u, _, _ in flat(feather(r.index, r.vectors, Reranker(), 50, 10))]
    texts = {(c, u): t for _, c, u, t, _ in flat(feather(r.index, r.vectors, Reranker(), 50, 10))}
    capped = [(c, u) for _, c, u, _, _ in flat(feather(r.index, r.vectors, Reranker(), 50, 3))]
    lone = next(k for k in fused if "lmark" in texts[k])
    best = next(k for k in fused if "bmark" in texts[k])
    assert len([k for k in fused if k[0] != lone[0]]) >= 20 and fused.index(lone) >= 20      # 20 units of the fused order lie above L
    assert sum(k[0] == lone[0] for k in fused) == 1 and capped.index(lone) < 20             # its note's only unit, in the capped window
    assert fused.index(best) < 20 and [k for k in fused if k[0] == best[0]].index(best) >= 3   # B: its note's 4th or later, in the first 20
    # B is not a reserved unit: it is its note's 4th or later by fused score (the check above), and a note reserves only its best
    capsys.readouterr()
    got = {limit: feather(r.index, r.vectors, r.reranker, limit, 3) for limit in (1, 8, 20)}
    lines = answered(capsys.readouterr().err)
    sent = rerank_requests(stub)
    assert len(sent) == 3 and all(len(docs) == 21 and docs == sent[0] for docs in sent)     # the fused first 20 and L
    assert any("lmark" in doc for doc in sent[0])                                          # L's document is in the request
    assert any("bmark" in doc for doc in sent[0])
    request_notes = len({key[0] for doc in sent[0] for key, text in texts.items() if text in doc})   # distinct notes among the documents
    for limit, answer in got.items():
        units = flat(answer)
        assert "bmark" in units[0][3] and units[0][0] == 1                                # B holds rank 1 ...
        assert answer["notes"][0]["units"][0]["unitId"] == best[1]                         # ... and is the first unit of its note
        if limit >= 8:
            found = next(unit for unit in units if "lmark" in unit[3])
            assert found[4] is not None and found[0] <= 4                                  # L has relevance and a rank of 4 or less
    assert view(got[1]) == view(got[20])[:1] and view(got[8]) == view(got[20])[:8]
    assert len(lines) == 3
    for line in lines:
        assert (line["reranker"], line["rerank_documents"], line["rerank_notes"]) == ("used", "21", str(request_notes))
        assert line["rerank_reserved"] == "1" and int(line["beyond_cap"]) >= 1


# -- AC-28 ---------------------------------------------------------------------------------------------------------------


def test_where_the_reserved_units_are_already_among_the_first_twenty_the_candidates_are_the_fused_first_twenty(rig, stub, capsys):
    stub.score_fn = score_fn
    r = rig(embed=False)
    # five notes of five sections each (25 units): every note is in the capped window (units_per_note 3), and each best unit leads
    put_notes(r.index, {f"flat-{k}": "".join(f"# F{k}{j}\n\n{' '.join([Q] * (40 - 3 * k - j))} f{k}{j}\n\n" for j in range(5)) for k in range(5)})
    until(lambda: r.reranker.state == "ready")
    chosen, outside, fused = expected_candidates(r.index, r.vectors, 3, Q)
    assert len(fused) > 20 and outside == 0 and chosen == fused[:20]
    for limit in (8, 20):
        capsys.readouterr()
        feather(r.index, r.vectors, r.reranker, limit, 3)
        line = answered(capsys.readouterr().err)[0]
        assert (line["rerank_reserved"], line["rerank_documents"], line["rerank_digest"]) == ("0", "20", digest_of(fused[:20]))
    assert all(len(docs) == 20 for docs in rerank_requests(stub))


# -- AC-29 ---------------------------------------------------------------------------------------------------------------


def two_unit_notes(count: int, boosted: int) -> dict[str, str]:
    """`count` notes of two sections each: the first section of note k has the query's word fewer times the larger k, and the
    second sections of the first `boosted` notes have it more often than the first sections of the last notes."""
    return {f"two-{k:02d}": f"# A{k}\n\n{' '.join([Q] * (60 - k))} a{k:02d}\n\n# B{k}\n\n"
            f"{' '.join([Q] * ((58 - k) if k < boosted else 5))} b{k:02d}\n\n" for k in range(count)}


def check_request(r, stub, capsys, per: int, limits, query: str = Q, expect_outside: int | None = None):
    chosen, outside, fused = expected_candidates(r.index, r.vectors, per, query)
    assert len(chosen) == min(20, len(fused)) + outside <= 30
    answers = {}
    for limit in limits:
        before = len(rerank_requests(stub))
        capsys.readouterr()
        answer = search(r.index, r.vectors, {"query": query, "versions": "all", "limit": limit, "units_per_note": per}, OP, r.reranker)
        line = answered(capsys.readouterr().err)[0]
        calls = rerank_requests(stub)[before:]
        assert len(calls) == 1 and len(calls[0]) == len(chosen) <= 30, (per, limit)
        assert line["rerank_digest"] == digest_of(chosen) and line["rerank_documents"] == str(len(chosen)), (per, limit)
        assert line["rerank_reserved"] == str(outside), (per, limit)
        answers[limit] = answer
    for small in answers:                                                  # AC-1's property, for this `units_per_note`
        for large in answers:
            if small < large:
                assert view(answers[small]) == view(answers[large])[:small], (per, small, large)
    if expect_outside is not None:
        assert outside == expect_outside
    return chosen, outside, fused


@pytest.mark.parametrize("per", [3, 1])
def test_ac1_fixture_requests_follow_step_7_at_every_limit(rig, stub, capsys, per):
    r, _ = ready_rig(rig, stub)
    chosen, outside, fused = check_request(r, stub, capsys, per, (*range(1, 9), 20, 50), query="lantern harbour supply")
    assert chosen == fused[:20] and outside == 0                          # every reserved unit lies among the fused first 20 here


@pytest.mark.parametrize("per", [1, 3])
def test_on_more_than_twenty_notes_the_request_holds_the_fused_first_twenty_and_the_best_units_of_the_window_notes_beyond_them(rig, stub, capsys, per):
    stub.score_fn = score_fn
    r = rig(embed=False)
    put_notes(r.index, two_unit_notes(24, 5))
    until(lambda: r.reranker.state == "ready")
    plain = search(r.index, r.vectors, {"query": Q, "versions": "all", "limit": 50, "units_per_note": per}, OP, Reranker())
    wide = search(r.index, r.vectors, {"query": Q, "versions": "all", "limit": 50, "units_per_note": 10}, OP, Reranker())
    assert len(plain["notes"]) == 24 and all(len(n["units"]) >= 2 for n in wide["notes"])     # each note reaches with 2 units
    chosen, outside, fused = check_request(r, stub, capsys, per, (1, 8, 20))
    if per == 1:                                                           # the capped window is the first 20 notes
        window = {cid for cid, _ in candidates_of(plain)}
        best = [next(k for k in fused if k[0] == cid) for cid in window]
        assert len(window) == 20 and set(chosen) == set(fused[:20]) | set(best)
        assert outside == sum(k not in set(fused[:20]) for k in best) == 5 and len(chosen) == 25
    else:                                                                  # the notes of the capped window: each one's best unit is a candidate
        window = {cid for cid, _ in candidates_of(plain)}
        assert len(window) >= 7 and {next(k for k in fused if k[0] == cid) for cid in window} <= set(chosen)


def test_with_fewer_than_twenty_units_the_request_holds_every_unit_of_the_fused_order(rig, stub, capsys):
    stub.score_fn = score_fn
    r = rig(embed=False)
    put_notes(r.index, {f"few-{k}": "".join(f"# S{k}{j}\n\n{' '.join([Q] * (12 - 3 * k - j))} s{k}{j}\n\n" for j in range(3)) for k in range(4)})
    until(lambda: r.reranker.state == "ready")
    chosen, outside, fused = check_request(r, stub, capsys, 3, (2, 20), expect_outside=0)
    assert len(fused) == 12 and chosen == fused


def test_two_notes_of_one_unit_each_are_both_candidates(rig, stub, capsys):
    r = rig(embed=False)
    put(r.index, "one", plain_note("text", "# Only\n\nA single zebrawort unit."))
    put(r.index, "two", plain_note("text", "# Other\n\nAnother zebrawort unit, in a second note."))
    until(lambda: r.reranker.state == "ready")
    chosen, outside, fused = check_request(r, stub, capsys, 1, (1, 5), query="zebrawort", expect_outside=0)
    assert len(chosen) == 2


# -- AC-30: `rerank_reserved` is 0 when no call was made; and a note's best unit is reserved when the last-slot rule kept another


def test_rerank_reserved_is_zero_when_no_rerank_call_is_made(rig, stub, capsys):
    r = rig(embed=False, rerank=False)
    put_notes(r.index, heavy_and_lone())
    plain = search(r.index, r.vectors, {"query": Q, "versions": "all", "limit": 50, "units_per_note": 10}, OP, Reranker())
    assert len(flat(plain)) > 20                                               # a reservation outside the first 20 would be counted
    capsys.readouterr()
    got = feather(r.index, r.vectors, r.reranker, 8, 3)
    line = answered(capsys.readouterr().err)[0]
    assert got["engines"]["reranker"] == "not_configured" and not rerank_requests(stub)
    assert (line["rerank_documents"], line["rerank_notes"], line["rerank_reserved"], line["rerank_digest"]) == ("0", "0", "0", "-")


def test_a_note_reserves_its_best_unit_when_the_last_slot_rule_kept_another(rig, stub, capsys, monkeypatch):
    """The one fixture with an `mdfy-v3-` fragment unit: at `units_per_note` 1 the rule puts fragment f2 (the higher vector,
    within the fused margin) in the place of f1, the note's best unit. 19 plain notes lead f2 and f1 lies among the fused first
    20, so a rule taking the capped list's first unit as the note's best would add f2 to the fused first 20 (21 documents, one added unit) and still send f1; the request must be the 20 documents."""
    from types import SimpleNamespace

    from test_semantic import CONTENT, anchor, digest, published
    stub.score_fn = score_fn
    r = rig(embed=False)
    put_notes(r.index, {f"plain-{i:02d}": f"# P{i}\n\n{Q} p{i:02d}\n\n" for i in range(19)})
    source = [f"Bench section {number}.\n\n".encode() for number in range(1, 6)]
    note = published(source)
    r.index.replace_note(CONTENT, digest(note), 0, len(note), cut_note(note))
    until(lambda: r.reranker.state == "ready")
    docs = {(cid, uid): doc for doc, cid, uid in r.index.reader().execute("SELECT doc, content_id, unit_id FROM docs WHERE kind = 'unit'")}
    plain_docs = [doc for (cid, uid), doc in sorted(docs.items()) if cid != CONTENT]
    frag = lambda number: docs[(CONTENT, anchor(number))]
    assert len(plain_docs) == 19
    words = [(frag(1), 1.0), *((doc, 0.995 - 0.0002 * i) for i, doc in enumerate(plain_docs)), (frag(2), 0.785), (frag(5), 0.0)]
    vector = [(frag(2), 1.0), (frag(1), 0.9), *((doc, 0.9) for doc in plain_docs), (frag(5), 0.0)]
    monkeypatch.setattr(r.index, "by_words", lambda *_: words)
    monkeypatch.setattr("kos_search.rank.by_exact", lambda *_: ([(doc, 1) for doc in docs.values()], None))
    monkeypatch.setattr(r.vectors, "precheck", lambda: None)
    monkeypatch.setattr(r.vectors, "query_vector", lambda *_: SimpleNamespace(embed_ms=0, requests=0, costs=[], status=None, vector=None))
    monkeypatch.setattr(r.vectors, "rank", lambda *_: vector)
    request = {"query": Q, "versions": "all", "limit": 50}
    capped = search(r.index, r.vectors, {**request, "units_per_note": 1}, OP, Reranker())
    fused = search(r.index, r.vectors, {**request, "units_per_note": 10}, OP, Reranker())
    kept = [u["unitId"] for n in capped["notes"] if n["contentId"] == CONTENT for u in n["units"]]
    order = [(c, u) for _, c, u in sorted((u["rank"], n["contentId"], u["unitId"]) for n in fused["notes"] for u in n["units"])]
    assert kept == [anchor(2)]                                                 # the rule put f2 in f1's place
    assert order[0] == (CONTENT, anchor(1)) and order.index((CONTENT, anchor(2))) >= 20   # f1 leads, f2 lies outside the first 20
    capsys.readouterr()
    search(r.index, r.vectors, {**request, "limit": 8, "units_per_note": 1}, OP, r.reranker)
    line = answered(capsys.readouterr().err)[0]
    sent = rerank_requests(stub)[-1]
    assert any("Bench section 1." in doc for doc in sent) and not any("Bench section 2." in doc for doc in sent)
    assert (line["rerank_documents"], line["rerank_notes"], line["rerank_reserved"]) == ("20", "20", "0")


# -- AC-34 and AC-35 (Amendment 4) ---------------------------------------------------------------------------------------


def test_a_unit_near_the_twentieth_place_stays_a_candidate_while_best_units_are_added(rig, stub, capsys):
    """C6's shape: five strong notes of five sections (25 units) and two one-unit notes in the capped window, whose units lie
    beyond the fused first 20. F is the 19th unit of the fused order and not its note's best; the stub scores it highest."""
    stub.score_fn = lambda query, document: 0.5
    r = rig(embed=False)
    bodies = {f"strong-{k}": "".join(f"# H{k}{j}\n\n{' '.join([Q] * (60 - 3 * k - 6 * j))} h{k}{j}\n\n" for j in range(5)) for k in range(5)}
    bodies |= {"lone-a": f"# La\n\n{' '.join([Q] * 6)} lamark\n\n", "lone-b": f"# Lb\n\n{' '.join([Q] * 4)} lbmark\n\n"}
    put_notes(r.index, bodies)
    until(lambda: r.reranker.state == "ready")
    wide = flat(feather(r.index, r.vectors, Reranker(), 50, 10))
    fused = [(c, u) for _, c, u, _, _ in wide]
    texts = {(c, u): t for _, c, u, t, _ in wide}
    capped = [(c, u) for _, c, u, _, _ in flat(feather(r.index, r.vectors, Reranker(), 50, 3))]
    target = fused[18]
    lones = [k for k in fused if "lamark" in texts[k] or "lbmark" in texts[k]]
    assert [k for k in fused if k[0] == target[0]].index(target) >= 1              # F is not its note's best
    assert all(fused.index(k) >= 20 and k in capped[:20] for k in lones) and len(lones) == 2   # beyond the first 20, in the window
    mark = next(word for word in texts[target].split() if word.startswith("h") and word[1:].isdigit())
    stub.score_fn = lambda query, document: 0.99 if mark in document else 0.5
    capsys.readouterr()
    got = {limit: feather(r.index, r.vectors, r.reranker, limit, 3) for limit in (8, 20)}
    lines = answered(capsys.readouterr().err)
    sent = rerank_requests(stub)[-2:]
    assert any(mark in doc for doc in sent[0])                                      # F's document is in the request
    assert all(len(docs) == 22 and docs == sent[0] for docs in sent)
    assert all(any(m in doc for doc in sent[0]) for m in ("lamark", "lbmark"))
    expected = [k for k in fused if k in set(fused[:20]) | set(lones)]
    assert [next(k for k in expected if texts[k] in doc) for doc in sent[0]] == expected   # in fused order
    for answer in got.values():
        units = flat(answer)
        assert mark in units[0][3] and units[0][0] == 1 and units[0][4] is not None
    assert view(got[8]) == view(got[20])[:8]
    assert [(l["rerank_documents"], l["rerank_reserved"]) for l in lines] == [("22", "2")] * 2


def test_the_request_never_sends_more_than_thirty_documents(rig, stub, capsys):
    """At `units_per_note` 1: four strong notes of six sections fill the fused first 20, fourteen one-unit notes lie beyond it,
    all in the window: the ten first in fused order are added, and the other four are not."""
    stub.score_fn = score_fn
    r = rig(embed=False)
    bodies = {f"strong-{k}": "".join(f"# H{k}{j}\n\n{' '.join([Q] * (60 - 3 * k - 6 * j))} h{k}{j}\n\n" for j in range(6)) for k in range(4)}
    bodies |= {f"lone-{i:02d}": f"# L{i}\n\n{' '.join([Q] * (16 - i))} lone{i:02d}\n\n" for i in range(14)}
    put_notes(r.index, bodies)
    until(lambda: r.reranker.state == "ready")
    wide = flat(feather(r.index, r.vectors, Reranker(), 50, 10))
    fused = [(c, u) for _, c, u, _, _ in wide]
    texts = {(c, u): t for _, c, u, t, _ in wide}
    lones = [k for k in fused if "lone" in texts[k]]
    assert len(lones) == 14 and all(fused.index(k) >= 20 for k in lones) and len({k[0] for k in fused[:20]}) == 4
    capsys.readouterr()
    feather(r.index, r.vectors, r.reranker, 20, 1)
    line = answered(capsys.readouterr().err)[0]
    sent = rerank_requests(stub)[-1]
    assert len(sent) == 30 and (line["rerank_documents"], line["rerank_reserved"]) == ("30", "10")
    expected = fused[:20] + sorted(lones, key=fused.index)[:10]
    assert [next(k for k in fused if texts[k] in doc) for doc in sent] == expected
    assert not any(texts[k] in doc for k in sorted(lones, key=fused.index)[10:] for doc in sent)
    chosen, outside, _ = expected_candidates(r.index, r.vectors, 1, Q)
    assert chosen == expected and outside == 10
