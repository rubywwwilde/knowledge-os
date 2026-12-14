---
id: DEC-099
title: Harness containers end with the service, and each start sweeps what an earlier process left, by label
status: accepted
date: 2026-12-14
decided_by: architect
---

## Context

SPEC-109, part C. A hard kill of the service (SIGKILL, a crashed interpreter) runs no cleanup. The broker container then served
until its own deadline (up to 720 s), its named volumes (one holding the source text) stayed for good, and no start looked for what
an earlier process left. The acceptance of `edc0298` found the broker container still running after a kill.

## Options

- Only a sweep at start. Lost: between the kill and the next start (which may never come) the broker still forwards the worker's
  model requests that no meter of the host books, and the source text stays on disk.
- Docker's own lifetime tools (`--stop-timeout`, an init process, a container that watches the host's PID). Lost: none of them
  ties a container to a process outside Docker's VM.
- Tie the broker to its host's pipe: the host keeps the broker's stdin open for the call's life, and the broker stops at its end
  of file (measured: a killed `docker run -i` client closes the container's stdin). Bound the worker by its own
  clock (`timeout` inside the container), since its stdin carries the prompt and must close. Label everything a call makes, and
  sweep at each start what carries this instance's label and another start's. Chosen.
- Name-pattern sweep without labels. Lost: two instances on one Mac share the pattern; one start would remove the other's live
  containers.

## Decision

The broker ends when its host's pipe ends; the worker ends by `timeout` with the call's remaining seconds; every container and volume
of a call carries `knowledge-os.harness.instance` (a hash of the instance directory, never the path) and
`knowledge-os.harness.start` (random per process); with the Harness profile, each start verifies the sandbox as a call does and then
removes, in the background, this instance's containers and volumes of other starts, and logs `HARNESS_LEFTOVERS_SWEPT`.

## Consequences

- A kill leaves no broker that forwards requests, and a worker for at most the call's own time; the next start removes the rest.
- Until that next start, the call's `-input` volume, which holds the source text, stays on the Mac; a service that never
  starts again leaves it until it is removed by hand.
- Containers and volumes made before this change carry no label and are never swept; they are removed by hand once.
- A caller without the door (CLI, tests) sets no labels and runs no sweep.
