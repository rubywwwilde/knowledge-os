"""The long note with parts that the web, server and search tests ask for (SPEC-099, B6).

`python -B tests/parts_cases.py long OUT.md [text]` copies the frozen long note (600 topics over 600 fragments in 65 parts,
kind PPTX, or kind text with the argument `text`) to OUT.md. The earlier writer that generated it (`text_guide.publish_text`)
is removed by SPEC-099, so the notes are frozen bytes in `tests/fixtures/parts_long/`: nothing writes them again.
"""
import shutil
import sys
from pathlib import Path

FROZEN = Path(__file__).parent / "fixtures" / "parts_long"

if __name__ == "__main__":
    if sys.argv[1:2] != ["long"] or len(sys.argv) < 3:
        raise SystemExit("usage: parts_cases.py long OUT.md [text]")
    kind = "text" if sys.argv[3:4] == ["text"] else "pptx"
    shutil.copyfile(FROZEN / f"long_{kind}.md", sys.argv[2])
    print("wrote", sys.argv[2])
