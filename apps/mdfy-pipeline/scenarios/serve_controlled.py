"""Launch the normal service with test-only controls on inherited pipes."""

import argparse
import json
import os
import select
from threading import Event

from memory_os.cli import main
from memory_os.door import DoorHooks


def run() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", required=True)
    parser.add_argument("--port", default="0")
    parser.add_argument("--control-fd", required=True, type=int)
    parser.add_argument("--events-fd", required=True, type=int)
    parser.add_argument("--hold", action="append", choices=("pre_take", "post_start"), default=[])
    args = parser.parse_args()
    pending = bytearray()

    def boundary(name: str, stopping: Event):
        os.write(args.events_fd, (json.dumps({"boundary": name}) + "\n").encode("ascii"))
        if name not in args.hold:
            return
        while not stopping.is_set():
            newline = pending.find(b"\n")
            if newline >= 0:
                command = bytes(pending[:newline])
                del pending[: newline + 1]
                if command != f"release {name}".encode("ascii"):
                    raise RuntimeError("unexpected control command")
                return
            ready, _, _ = select.select([args.control_fd], [], [], 0.05)
            if ready:
                data = os.read(args.control_fd, 4096)
                if not data:
                    raise RuntimeError("control pipe closed")
                pending.extend(data)

    hooks = DoorHooks(
        pre_take=lambda stopping: boundary("pre_take", stopping),
        post_start=lambda stopping: boundary("post_start", stopping),
        wait_entered=lambda stopping: boundary("wait_entered", stopping),
    )
    return main(["serve", "--instance", args.instance, "--port", args.port], hooks=hooks)


if __name__ == "__main__":
    raise SystemExit(run())
