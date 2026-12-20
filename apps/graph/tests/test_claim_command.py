"""Full staged process, with a test Lake, real note reader and in-memory transport."""

import hashlib
import json

from harness_support import events

from extraction_support import obj, value
from kos_graph.store import Store
from staged_support import links, roots
from test_amendment34 import ALL_TRANSCRIPTS, CALL, NOTES, READER, stand  # noqa: F401
from test_egress import scripted, use_file  # noqa: F401
from test_extraction_cli import last, process
from test_openrouter import priced


def test_speech_link_is_bound_to_one_holder_and_exact_bytes(stand, scripted, capsys, monkeypatch):
    lake, data, tmp = stand
    lake.files = {"S9": (CALL, None), "S1": (CALL, None)}
    use_file(monkeypatch, tmp, ALL_TRANSCRIPTS)
    phrase = "И Тимур Касенов, он отвечает за финансовую модель."
    scripted.replies = [
        priced(roots(obj("p1", "person", "Тимур Касенов", phrase))),
        priced(links(value("v1", "p1", "role", "отвечает за финансовую модель", phrase),
                     value("v2", "p1", "role", "директор", "Директор обсуждал документы."))),
    ]
    args = ("--all", "--passes", "staged", "--log-level", "6")
    code, out, log = process(lake, data, capsys, *args)
    assert code == 0 and last(out)["done"] == 1 and len(scripted.posted) == 2
    assert "CLAIM_BOUND" in log and phrase not in log
    db = Store.open(data, write=False)
    try:
        claims = db.q("SELECT * FROM asrt_assertions WHERE relation_key='role'")
        assert len(claims) == 1
        assertion = claims[0]
        holders = {r["file_id"] for r in events(log, "GRAPH_HOLDER_OBSERVED")}
        assert holders == {hashlib.sha256(file.encode()).hexdigest() for file in lake.files}
        selected, = events(log, "NOTE_RUN_STARTED")
        assert selected["file_id"] == hashlib.sha256(b"S1").hexdigest()
        decisions = events(log, "GRAPH_CLAIM_DECISION")
        assert [int(r["original_claim"]) for r in decisions] == list(range(len(decisions)))
        results = events(log, "GRAPH_ASSERTION_RESULT")
        assert [d["claim"] for d in decisions if d["action"] == "offered"] == [r["claim"] for r in results]
        digest = hashlib.sha256(assertion["key"].encode()).hexdigest()
        bound, = [row for row in events(log, "CLAIM_BOUND") if row["assertion_sha256"] == digest]
        assert results[int(bound["claim"])]["assertion_sha256"] == digest
        assert selected["run"] == bound["run"] and bound["file_id"] == selected["file_id"]
        rec = json.loads(db.one("SELECT draft_json FROM draft_drafts")["draft_json"])["claimEvidence"]
        ev = next(f["evidence"] for f in rec["facts"] if f["key"] == assertion["key"])
        note = READER.read_speech_note(NOTES["call.md"])
        assert ev["fileId"] == assertion["file"] == "S1"
        assert ev["byteSpace"] == "transcript" and ev["unit"] == "segment:4"
        assert ev["wording"] == note["transcript"][ev["start"]:ev["end"]].decode() == phrase
        assert (ev["location"]["startMs"], ev["location"]["endMs"]) == tuple(note["timeline"][4][:2])
        assert ev["quote"] == phrase and phrase.encode() not in NOTES["call.md"]
    finally:
        db.close()
    code, out, log = process(lake, data, capsys, *args)
    assert code == 0 and last(out)["unchanged"] == 1 and len(scripted.posted) == 2
