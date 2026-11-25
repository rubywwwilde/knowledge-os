"""Call the library directly on a fictional host PPTX deck and print its response.

Usage: read_host_pptx.py ABSOLUTE_PATH EXPECTED_SHA256 [--reverify SAVED_RESULT_JSON]

Roles come from `ModelRoles.from_env()`, as the service builds them: with no page model configured
no picture leaves the machine. Standard output holds one JSON object; the trace goes to standard
error. With `--reverify` the note is re-derived from the saved result and freshly verified bytes,
with no model call.
"""

import argparse
import json
import logging
import sys
from dataclasses import asdict

from memory_os.pptx_reader import read_host_pptx


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("absolute_path")
    parser.add_argument("sha256")
    parser.add_argument("--reverify", metavar="SAVED_RESULT_JSON", help="Re-derive the note from an earlier result")
    arguments = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    saved = None
    if arguments.reverify:
        try:
            with open(arguments.reverify, encoding="utf-8") as handle:
                saved = json.load(handle)
        except (OSError, ValueError):
            saved = {}
        if not isinstance(saved, dict):
            saved = {}  # not an object: a re-derivation that finds no provenance
    result = read_host_pptx(arguments.absolute_path, arguments.sha256, saved=saved)
    print(json.dumps(asdict(result), ensure_ascii=False))
    return int(result.reason is not None)


if __name__ == "__main__":
    raise SystemExit(main())
