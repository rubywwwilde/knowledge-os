"""The real service (`memory_os.cli serve`) with two things replaced, for `apps/server/src/PipelineHeldDescriptions.test.ts` (SPEC-327, 5e):
the check of the container runtime and the description itself. The folder in `FICTIONAL_CONTROL` steers it: `docker_down` says that Docker is
away; `log` gets a line for every conversion and every description that begins, and for every description that is stored.

`FICTIONAL_FIRST_STARTS_FAIL=1`: the first start of each description times out. `FICTIONAL_REFUSED`: how many of the first descriptions are
refused for good at their first epoch. `FICTIONAL_SECONDS`: how long one takes."""

import json
import os
import time
from pathlib import Path

from memory_os import cli, dependencies, door_steps, harness_worker
from memory_os.door_store import DoorStore

control = Path(os.environ["FICTIONAL_CONTROL"])
convert = door_steps.convert
finish_description = DoorStore.finish_description


def say(*words):
    with (control / "log").open("a") as log:
        log.write(" ".join(map(str, words)) + "\n")


def said(*words):
    path = control / "log"
    return path.exists() and " ".join(map(str, words)) in path.read_text().splitlines()


def container(trace):
    return dependencies.Verdict("down", "docker_unavailable") if (control / "docker_down").exists() else dependencies.UP


def converted(item, *args, **kwargs):
    say("convert", item["sha256"])
    return convert(item, *args, **kwargs)


def describe(item, *args, **kwargs):
    digest, again = item["sha256"], said("begin", item["sha256"])
    refused = not again and (control / "log").read_text().count("\nrefused ") < int(os.environ.get("FICTIONAL_REFUSED", "0"))
    say("begin", digest)
    time.sleep(float(os.environ.get("FICTIONAL_SECONDS", "0")))
    if refused:
        say("refused", digest)
        return door_steps.StepResult("failed", "model_key_refused")
    if not again and os.environ.get("FICTIONAL_FIRST_STARTS_FAIL"):
        say("timeout", digest)
        return door_steps.StepResult("failed", "model_timeout")
    markdown = json.loads(item["note"])["markdown"].replace("---\n", "---\nenriched_by: m-local\n", 1) + "\nDescribed.\n"
    return door_steps.StepResult("done", "described", door_steps._note(markdown), model="m-local")


def finish(self, item, unit, outcome, *args, **kwargs):
    result = finish_description(self, item, unit, outcome, *args, **kwargs)
    if outcome == "done":
        say("described", item["sha256"])
    return result


# No command of Docker runs, whether or not this machine has it.
harness_worker.sandbox_checked = harness_worker.sandbox_rechecked = lambda trace, layer="-": "unix:///invented/docker.sock"
harness_worker.sweep_leftovers = lambda trace, layer="-": None
dependencies._container_check = container
door_steps.convert = converted
door_steps.describe = describe
DoorStore.finish_description = finish
raise SystemExit(cli.main())
