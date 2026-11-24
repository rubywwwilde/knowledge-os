"""Call the library directly on a fictional host PDF and print its response."""

import argparse
import json
import logging
from dataclasses import asdict

from memory_os import read_host_pdf


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("absolute_path")
    parser.add_argument("sha256")
    parser.add_argument("--debug", action="store_true", help="Show PDF reader debug events")
    arguments = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if arguments.debug:
        logging.getLogger("memory_os.reader").setLevel(logging.DEBUG)
    result = read_host_pdf(arguments.absolute_path, arguments.sha256)
    print(json.dumps(asdict(result), ensure_ascii=False))
    return int(result.reason is not None)


if __name__ == "__main__":
    raise SystemExit(main())
