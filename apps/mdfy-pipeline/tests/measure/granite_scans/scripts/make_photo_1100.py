"""Scale the photo of the corpus to 1100 x 1556 (1.71 megapixels) for SPEC-115 Amendment 3's `photo-1100`.

Usage: python -I make_photo_1100.py SOURCE_JPEG OUTPUT_JPEG
Lanczos resampling, JPEG quality 90. Both paths are arguments; nothing else is read or written. Needs Pillow (the
measurement scripts' interpreter has it). The output is a picture within the image route's raster limit."""

import sys

from PIL import Image

WIDTH, HEIGHT, QUALITY = 1100, 1556, 90


def main(argv):
    if len(argv) != 2:
        raise SystemExit("usage: make_photo_1100.py SOURCE_JPEG OUTPUT_JPEG")
    with Image.open(argv[0]) as source:
        scaled = source.convert("RGB").resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    scaled.save(argv[1], "JPEG", quality=QUALITY)


if __name__ == "__main__":
    main(sys.argv[1:])
