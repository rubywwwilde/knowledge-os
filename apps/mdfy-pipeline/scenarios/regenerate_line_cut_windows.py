"""Regenerate `tests/fixtures/line_cut_windows.json`, the frozen window listing of `test_line_cuts.py`.

    uv run --locked python scenarios/regenerate_line_cut_windows.py [SRC_PATH]

`SRC_PATH` is a copy of the module's `src/` taken before the change that the fixture should guard
against; without it the listing is taken from this tree. The listing holds cut positions only.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tests")]

import line_text_fixtures as fixtures  # noqa: E402
import test_line_cuts as cuts  # noqa: E402

source = os.path.abspath(sys.argv[1]) if sys.argv[1:] else cuts.THIS_TREE
texts = cuts.window_texts(fixtures.generate(20261123))
with open(cuts.FROZEN, "w") as stream:
    json.dump({"texts": len(texts), "windows": cuts.listing(source, texts)}, stream)
    stream.write("\n")
print(f"froze {len(texts)} texts from {source}")
