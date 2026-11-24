"""Call the library directly on a fictional host DOCX and print its JSON response.

Usage: read_host_docx.py ABSOLUTE_PATH EXPECTED_SHA256 [--reverify SAVED_JSON]
Page-model roles come from the environment (ModelRoles.from_env).
Standard output is one JSON object; the trace goes to standard error. Exit 1 on a refusal or failure.
"""

import argparse
import json
import logging
import sys

from memory_os.converters.docx import read_host_docx, reverify_docx
from memory_os.model_roles import ModelRoles


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("absolute_path")
    parser.add_argument("sha256")
    parser.add_argument("--reverify", metavar="SAVED_JSON",
                        help="Re-derive the note saved in this earlier output instead of converting")
    arguments = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    if arguments.reverify:
        with open(arguments.reverify, encoding="utf-8") as handle:
            result = reverify_docx(arguments.absolute_path, arguments.sha256, json.load(handle))
    else:
        result = read_host_docx(arguments.absolute_path, arguments.sha256, roles=ModelRoles.from_env())
    print(json.dumps(result.to_json(), ensure_ascii=False))
    return int(result.reason is not None)


if __name__ == "__main__":
    raise SystemExit(main())
