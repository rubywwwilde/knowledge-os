"""Call the library directly on a fictional host TXT or Markdown file and print its response.

Usage: read_host_text.py ABSOLUTE_PATH EXPECTED_SHA256

Standard output holds one JSON object (`outcome`, `reason`, `markdown`, `spans`, `operation_id`); the timestamped
trace goes to standard error. The source encoding is read from the bytes by the rule of SPEC-023; the settings
`MEMORY_OS_LEGACY_TEXT_ENCODING` and `MEMORY_OS_CSV_LEGACY_ENCODING` apply as the service reads them. The exit
code is 1 on any refusal or failure.
"""

import argparse
import json
import logging
import sys

from memory_os.reader import read_host_text

UNSUPPORTED = {"unsupported_format", "empty_source"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("absolute_path")
    parser.add_argument("sha256")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    result = read_host_text(arguments.absolute_path, arguments.sha256)
    outcome = "done" if result.reason is None else "unsupported" if result.reason in UNSUPPORTED else "failed"
    print(json.dumps({"operation_id": result.operation_id, "sha256": result.sha256, "reader": result.reader,
                      "outcome": outcome, "reason": result.reason, "markdown": result.markdown,
                      "spans": result.spans}, ensure_ascii=False))
    return int(result.reason is not None)


if __name__ == "__main__":
    raise SystemExit(main())
