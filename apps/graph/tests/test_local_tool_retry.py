"""A local tool start is repaired without exposing the withheld, cut reply."""

from c12_support import RUNAWAY, CutStand, cut_reply, short_reply, turn_request
from kos_graph.harness import broker


def test_local_cut_retry_only_delivers_the_second_tool_with_object_input(monkeypatch):
    cut, retry = cut_reply(), short_reply()
    for reply in (cut, retry):
        del reply["events"][1]["content_block"]["input"]
    stand = CutStand(monkeypatch, [cut, retry])
    try:
        monkeypatch.setattr(broker, "DOCKER_HOST_NAME", "127.0.0.1")
        stand.recipient = broker._recipient(dict(stand.recipient, free=True, upstream_pin=False))
        stand.start(budget=broker.Budget(0.1, 2, free=True))
        response = stand.post(turn_request())
        assert response.status == 200 and RUNAWAY.encode() not in response.body
        assert len(stand.upstream.seen) == 2
        first, second = stand.rows_of("outcome")
        assert (first["withheld"], first["delivered"], first["finish"]) == ("retry", "-", "max_tokens")
        assert (second["delivered"], second["tool"], second["finish"]) == ("ok", "write", "tool_use")
        assert stand.budget.charged == stand.budget.settled == 0
        assert response.events() == short_reply()["events"]
    finally:
        stand.stop()
