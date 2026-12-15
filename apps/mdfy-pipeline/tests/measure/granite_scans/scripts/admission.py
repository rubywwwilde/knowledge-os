"""SPEC-115 part 3 step 1, as measured: which pages of a PDF are full-page scans (no native text, one bitmap covering at
least 70 % of the page). argv: pdf... -> prints JSON. Also importable: admitted(pdf_path) -> list of dicts."""
import json, sys
import pypdfium2, pypdfium2.raw as raw


def admitted(path):
    out = []
    for i, page in enumerate(pypdfium2.PdfDocument(path)):
        w, h = page.get_size()
        chars = len(page.get_textpage().get_text_range().strip())
        cover = 0.0
        for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]):
            l, b, r, t = obj.get_bounds()
            cover = max(cover, (r - l) * (t - b) / (w * h))
        out.append({"page": i + 1, "native_chars": chars, "bitmap_cover": round(cover, 3),
                    "full_page_scan": chars == 0 and cover >= 0.70})
    return out


if __name__ == "__main__":
    print(json.dumps({p: admitted(p) for p in sys.argv[1:]}, indent=1))
