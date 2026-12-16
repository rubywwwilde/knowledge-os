---
id: T-168
title: The pipeline's Harness broker does not read a missing descriptor as a host that is gone
status: backlog
roadmap: R-04
created: 2026-12-16
updated: 2026-12-16
---

## Goal

The pipeline's Harness broker (`src/memory_os/harness_broker.py`, `_watch_host`, SPEC-109 C1) treats a standard input
with no file descriptor as a host that is gone: `fileno()` raising is caught like the end of file, so the broker stops
serving within a fraction of a second. "No descriptor" is not "host gone". T-127 found and fixed the same reading in the
graph's twin of this code (`apps/graph/src/kos_graph/harness/stub_broker.py` and `broker.py`); here the broker should take
the descriptor first and, when there is none, watch nothing.

Why it waits: it is outside T-127: it is another module's broker, and in production its standard input is always the host's real
pipe, so nothing breaks today; only a caller or a test that hands the broker a stand-in without a descriptor sees it.
Return when the pipeline's broker gets a host watcher like T-127's, or when that broker's stub or its host watch is next
touched.

## Acceptance criteria

- [ ] With a standard input that has no file descriptor, the broker keeps serving until its own deadline; a test shows
  this and fails on the code before the change.
- [ ] With the host's real pipe, its end of file still stops the broker at once (SPEC-109 C1 unchanged), shown by the
  existing tests.

## Evidence

- 2026-12-16 · Implementer of T-127 (Sonnet): the graph's `broker.py::_watch_host` with `sys.stdin.buffer` a `BytesIO`
  sets `gone` within 0.3 s; the pipeline's `harness_broker.py::_watch_host` has the identical code (`fileno()` inside
  the `try` whose `except (OSError, ValueError, AttributeError)` sets the event).

## Work log

- 2026-12-16 · Orchestrator (line 5) · Opened at the product session's word, which reserved the number, during T-127's
  build. Stopping point: waits for its trigger.
