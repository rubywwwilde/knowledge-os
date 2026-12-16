"""SPEC-121: invented inputs and measures shared by the SPEC-121 tests (Dauren Alzhanov's bakery in Almaty).

Words are counted as a multiset, as the specification measures them, so a short lost line cannot hide in another text."""

import hashlib
import io
import re
from collections import Counter
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

import spec118_pictures as pictures

LABEL = "Lines read inside the table above that could not be placed in its cells:"
FIXTURE = Path(__file__).with_name("fixtures") / "spec121" / "page-with-text-below.pdf"
FIXTURE_SHA256 = "72ad4094a38247cb971c8864e11933028232b1d8a82de24c58b01ab62218c006"
# the lines each screenshot's table model leaves out today (measured 2026-12-16): seed -> (lines, words)
SCREENSHOT_LOSS = {2: (2, 23), 3: (2, 42), 4: (8, 96), 5: (5, 52)}
PDF_LOSS = {"shot4": (7, 105), "shot5": (7, 122), "below": (4, 61)}

needs_fonts = pictures.needs_fonts


def norm(text):
    return re.sub(r"\s+", " ", text).strip()


def count_words(text):
    return Counter(norm(text).split())


def screenshot(seed):
    return pictures.screenshot(seed=seed)[0]


def normalized(png):
    """The frame the host gives the worker: the picture normalized as the host does."""
    from memory_os import visual_input

    return visual_input.normalize_picture(png, unit=1).data


def picture_pdf(png, dpi=150):
    """A picture saved as a one-page scanned PDF (Pillow), as AC-2 builds it."""
    buffer = io.BytesIO()
    Image.open(io.BytesIO(png)).convert("RGB").save(buffer, "PDF", resolution=dpi)
    return buffer.getvalue()


def title_only_picture(size=(1240, 1754)):
    page = Image.new("L", size, 255)
    ImageDraw.Draw(page).text((120, 140), "Alzhanov Bakery weekly order", font=ImageFont.truetype(str(pictures.ARIAL), 64),
                              fill=10)
    return pictures.encode(page, "PNG")


def blank_tiff(frames=2):
    pages = [Image.new("L", (1224, 1584), 255) for _ in range(frames)]
    return pictures.encode(pages[0], "TIFF", save_all=True, append_images=pages[1:])


def fixture_pdf():
    data = FIXTURE.read_bytes()
    assert hashlib.sha256(data).hexdigest() == FIXTURE_SHA256
    return data


def note_lines(body):
    """The note's blocks, one per paragraph, with their line breaks flattened."""
    return [norm(block) for block in body.split("\n\n") if block.strip()]


SEARCH_SRC = Path(__file__).resolve().parents[2] / "search" / "src"
SEARCH_PYTHON = Path(__file__).resolve().parents[2] / "search" / ".venv" / "bin" / "python"
needs_search = pytest.mark.skipif(not (SEARCH_SRC.is_dir() and SEARCH_PYTHON.is_file()),
                                  reason="apps/search's locked environment is not installed (uv sync --locked there)")


def search_finds(note, query, folder):
    """Search's own cutter and lexical index (apps/search, loaded by path, in its own interpreter) on `note`:
    `{"units": N, "refusal": reason, "found": [text of every unit the query's words return]}`."""
    import json
    import subprocess

    path = Path(folder) / "note.md"
    path.write_text(note)
    done = subprocess.run([str(SEARCH_PYTHON), "-I", "-B", str(Path(__file__).with_name("spec121_search_probe.py")),
                           str(SEARCH_SRC), str(path), query], capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.strip().splitlines()[-1])
