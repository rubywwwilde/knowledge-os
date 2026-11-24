"""Call the library directly on a fictional host XLSX workbook or CSV file and print its response.

Usage: read_host_sheet.py ABSOLUTE_PATH EXPECTED_SHA256 --kind xlsx|csv [--reverify SAVED_RESULT_JSON]

`--kind` stands for the host's hint; the module never infers a kind from the file name. Roles come from
`ModelRoles.from_env()`, as the service builds them: with no page model configured no picture leaves the
machine. Standard output holds one JSON object (`sheets` for a workbook, `table` for a CSV); the trace goes to
standard error. With `--reverify` the note is re-derived from the saved result and freshly verified bytes, with
no model call. The exit code is 1 on any refusal or failure.
"""

import argparse
import json
import logging
import sys

from memory_os.sheet_reader import read_host_csv, read_host_xlsx, reverify_csv, reverify_xlsx


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("absolute_path")
    parser.add_argument("sha256")
    parser.add_argument("--kind", required=True, choices=("xlsx", "csv"))
    parser.add_argument("--reverify", metavar="SAVED_RESULT_JSON", help="Re-derive the note from an earlier result")
    arguments = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    if arguments.reverify:
        try:
            with open(arguments.reverify, encoding="utf-8") as handle:
                saved = json.load(handle)
        except (OSError, ValueError):
            saved = {}
        call = reverify_xlsx if arguments.kind == "xlsx" else reverify_csv
        result = call(arguments.absolute_path, arguments.sha256, saved)
    else:
        call = read_host_xlsx if arguments.kind == "xlsx" else read_host_csv
        result = call(arguments.absolute_path, arguments.sha256)
    print(json.dumps(result.to_json(), ensure_ascii=False))
    return int(result.reason is not None)


if __name__ == "__main__":
    raise SystemExit(main())
