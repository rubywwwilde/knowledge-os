"""Run last: every block of the trace sample was emitted by some test, with exactly its sample keys."""

import trace_support


def test_every_sample_block_was_emitted():
    assert set(trace_support.sample()) <= trace_support.SEEN, set(trace_support.sample()) - trace_support.SEEN
