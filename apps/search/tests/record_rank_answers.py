"""Records the answers of `search()` for the invented ranking stand (SPEC-068, AC-2 and AC-3).

Run at the commit before the change to `rank.py` (`5d67fce`) it writes `tests/fixtures/rank_5d67fce.json`; the tests
import `build`, `score` and `QUERY` from here to rebuild the same stand. It uses only what existed at that commit: the
stub provider, the providers test rig and the module's public `search`. The record holds no path, operation ID, time or
cost, so two runs write the same bytes.

    uv run --locked python tests/record_rank_answers.py [OUTPUT [WIDE_OUTPUT]]
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kos_search.cut import cut_note                      # noqa: E402
from kos_search.rank import search                       # noqa: E402
from kos_search.rerank import Reranker                   # noqa: E402
from stub import Stub                                    # noqa: E402
from support import content_id, note_id, plain_note      # noqa: E402

QUERY = "lantern harbour supply"
NOTES = 14
TARGET = 4             # the note whose strong passage the stub scores highest; it ranks fifth by fused score
LIMITS = (1, 2, 3, 4, 5, 6, 7, 8, 20)
UNITS_PER_NOTE = (3, 1)
OPERATION = "00000000-0000-0000-0000-000000000068"
FIXTURE_NAME = "rank_5d67fce.json"
OUTPUT = Path(__file__).resolve().parent / "fixtures" / FIXTURE_NAME


def note_name(k: int) -> str:
    return f"harbour-{k:02d}"


def note_bytes(k: int) -> bytes:
    """One strong passage (the query words repeated, fewer times for later notes) and two weak ones."""
    strong = " ".join([QUERY] * (NOTES - k)) + (" starfish" if k == TARGET else "") + f" mark{k}"
    body = f"# Strong {k}\n\n{strong}\n\n# Weak {k}a\n\nlantern once filler{k}a\n\n# Weak {k}b\n\nharbour once filler{k}b\n"
    return plain_note("text", body)


def build(index) -> dict[str, str]:
    """Put the invented notes into `index`; returns the content ID of each note name."""
    ids = {}
    for k in range(NOTES):
        raw = note_bytes(k)
        cid = content_id(note_name(k))
        index.replace_note(cid, note_id(raw), 1, len(raw), cut_note(raw))
        ids[note_name(k)] = cid
    return ids


WIDE_NOTES = 26
WIDE_PAIRS = 10        # the first ten notes hold two strong passages, so the first 20 units of the pool span only ten notes
WIDE_OUTPUT = OUTPUT.with_name("rank_wide_5d67fce.json")
WIDE_LIMITS = (1, 2, 3, 5, 8, 20, 50)


def wide_note_bytes(k: int) -> bytes:
    """A stand of more than 20 notes: notes below `WIDE_PAIRS` hold two strong passages, the others one weaker one."""
    first = " ".join([QUERY] * (50 - k if k < WIDE_PAIRS else 20 - (k - WIDE_PAIRS))) + f" mark{k}"
    body = f"# Strong {k}\n\n{first}\n"
    if k < WIDE_PAIRS:
        second = " ".join([QUERY] * (40 - k)) + (" starfish" if k == 6 else "") + f" extra{k}"
        body += f"\n# Second {k}\n\n{second}\n"
    return plain_note("text", body)


def build_wide(index) -> dict[str, str]:
    ids = {}
    for k in range(WIDE_NOTES):
        raw = wide_note_bytes(k)
        cid = content_id(f"wide-{k:02d}")
        index.replace_note(cid, note_id(raw), 1, len(raw), cut_note(raw))
        ids[f"wide-{k:02d}"] = cid
    return ids


def score(query: str, document: str) -> float:
    """The stub's score: a function of the document text only; the target passage has a score no other has."""
    if "starfish" in document:
        return 0.97
    return round(0.05 + 0.6 * int(hashlib.sha256(document.encode()).hexdigest()[:6], 16) / 0xFFFFFF, 6)


def shape(answer: dict) -> dict:
    return {"engines": answer["engines"],
            "notes": [{"contentId": note["contentId"], "score": note["score"],
                       "units": [{key: unit[key] for key in ("unitId", "score", "rank", "relevance", "matched", "via") if key in unit}
                                 for unit in note["units"]]} for note in answer["notes"]]}


def ask(index, vectors, reranker, limit: int, per: int) -> dict:
    return shape(search(index, vectors, {"query": QUERY, "versions": "all", "limit": limit, "units_per_note": per},
                        OPERATION, reranker))


def record() -> dict:
    from kos_search.embed import VectorEngine
    from kos_search.store import Index
    from test_providers import Rig, until

    out: dict = {"query": QUERY, "no_job": {}, "stub_500": {}, "stub_scores": {}}
    with tempfile.TemporaryDirectory() as directory:
        index = Index(Path(directory) / "plain").open()
        build(index)
        vectors = VectorEngine(index, None)
        for per in UNITS_PER_NOTE:
            for limit in LIMITS:
                out["no_job"][f"limit={limit},per={per}"] = ask(index, vectors, Reranker(), limit, per)
        index.close()
        for name in ("stub_500", "stub_scores"):
            stub = Stub()
            stub.score_fn = score
            (Path(directory) / name).mkdir()
            rig = Rig(Path(directory) / name, stub, embed=False)
            try:
                build(rig.index)
                until(lambda: rig.reranker.state == "ready")
                if name == "stub_500":
                    stub.mode = {"status": 500}
                limits = LIMITS if name == "stub_500" else (20, 50)
                for per in UNITS_PER_NOTE if name == "stub_500" else (3,):
                    for limit in limits:
                        out[name][f"limit={limit},per={per}"] = ask(rig.index, rig.vectors, rig.reranker, limit, per)
            finally:
                rig.close()
                stub.close()
    return out


def record_wide() -> dict:
    """The answers on the stand of more than 20 notes, without a reranker and with the stub's fixed scores."""
    from kos_search.embed import VectorEngine
    from kos_search.store import Index
    from test_providers import Rig, until

    out: dict = {"query": QUERY, "no_job": {}, "stub_scores": {}}
    with tempfile.TemporaryDirectory() as directory:
        index = Index(Path(directory) / "plain").open()
        build_wide(index)
        vectors = VectorEngine(index, None)
        for per in UNITS_PER_NOTE:
            for limit in WIDE_LIMITS:
                out["no_job"][f"limit={limit},per={per}"] = ask(index, vectors, Reranker(), limit, per)
        index.close()
        stub = Stub()
        stub.score_fn = score
        (Path(directory) / "rig").mkdir()
        rig = Rig(Path(directory) / "rig", stub, embed=False)
        try:
            build_wide(rig.index)
            until(lambda: rig.reranker.state == "ready")
            for per in UNITS_PER_NOTE:
                for limit in (20, 50):
                    out["stub_scores"][f"limit={limit},per={per}"] = ask(rig.index, rig.vectors, rig.reranker, limit, per)
        finally:
            rig.close()
            stub.close()
    return out


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def main() -> None:
    write(Path(sys.argv[1]) if len(sys.argv) > 1 else OUTPUT, record())
    write(Path(sys.argv[2]) if len(sys.argv) > 2 else WIDE_OUTPUT, record_wide())


if __name__ == "__main__":
    main()
