"""The copy of a Word file that Docling reads (SPEC-337). Docling's reader does not count as Word does, joins two parts of a list over
the text between them, drops items of a list that begins below its first level, and does not look into every wrapper. The copy
says the same as the file in a form it reads: numbers and notes as text, every run in its paragraph, plain lists.

Docling stays the only reader: nothing here goes into the note by itself."""

import re
import unicodedata
from copy import deepcopy

from lxml import etree

from .docx_numbers import MATH_BREAK, W, deleted, notes, numbers, own_text, paragraphs, value, whole

SPACE = "{http://www.w3.org/XML/1998/namespace}space"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
A_BLIP = "{http://schemas.openxmlformats.org/drawingml/2006/main}blip"
RAISED = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")
LOWERED = str.maketrans("0123456789+-", "₀₁₂₃₄₅₆₇₈₉₊₋")


def _open(node):
    for child in list(node):
        node.addprevious(child)
    node.getparent().remove(node)


def _properties(p):
    ppr = p.find(W + "pPr")
    if ppr is None:
        ppr = etree.Element(W + "pPr")
        p.insert(0, ppr)
    return ppr


def _write(p, text):
    run = etree.Element(W + "r")
    words = etree.SubElement(run, W + "t")
    words.text = text + " "
    words.set(SPACE, "preserve")
    _properties(p).addnext(run)


def _plain(root):
    """Accept the tracked changes, open every wrapper, take off the look of the runs."""
    for old in list(root.iter(MC + "Fallback")):       # a box has two copies, one for old programs: only the first one's words are read
        if any(next(c.iter(W + "txbxContent"), None) is not None for c in old.getparent().findall(MC + "Choice")):
            for box in list(old.iter(W + "txbxContent")):       # a picture that stands only here stays
                box.getparent().remove(box)
    for node in list(root.iter(W + "moveFrom", W + "pPrChange", W + "del")):
        if node.tag == W + "pPrChange" or node.getparent().tag not in (W + "rPr", W + "trPr"):
            node.getparent().remove(node)
    for row in list(root.iter(W + "tr")):
        if row.find(f"{W}trPr/{W}del") is not None:
            row.getparent().remove(row)
    for box in list(root.iter(W + "sdt", W + "customXml")):
        for name in ("sdtPr", "sdtEndPr", "customXmlPr"):
            for node in box.findall(W + name):
                box.remove(node)
        for content in box.findall(W + "sdtContent"):
            _open(content)
        _open(box)
    for run in list(root.iter(W + "r")):
        node = run.getparent()
        while (node.tag.startswith(W) and node.tag not in (W + "p", W + "r", W + "txbxContent")
               and any(a.tag == W + "p" for a in node.iterancestors())):
            above = node.getparent()
            _open(node)
            node = above
        look = run.find(W + "rPr")
        if look is not None:
            table = {"superscript": RAISED, "subscript": LOWERED}.get(value(look, "vertAlign"))
            text = "".join(t.text or "" for t in run.iter(W + "t"))
            if table and re.fullmatch(r"[0-9+\-]+", text):       # "10" raised by "6" is not "106"
                for t in run.iter(W + "t"):
                    t.text = (t.text or "").translate(table)
            run.remove(look)


def _even(table):
    """Give every row of a table the same width: Docling loses the rest of a table where a row is shorter than the one above it."""
    rows, widths = table.findall(W + "tr"), []
    for row in rows:
        look = row.find(W + "trPr")
        for _ in range(min(whole(value(look, "gridBefore"), 0), 63)):
            row.insert(0 if look is None else row.index(look) + 1, etree.Element(W + "tc"))
        for name in ("gridBefore", "gridAfter"):
            for node in look.findall(W + name) if look is not None else ():
                look.remove(node)
        widths.append(sum(whole(value(cell.find(W + "tcPr"), "gridSpan"), 1) for cell in row.findall(W + "tc")))
    grid = table.find(W + "tblGrid")
    for _ in range(min(max(widths, default=0) - len(grid if grid is not None else ()), 63) if grid is not None else 0):
        etree.SubElement(grid, W + "gridCol")
    for row, width in zip(rows, widths):
        for _ in range(min(max(widths) - width, 63)):
            etree.SubElement(row, W + "tc")


def word_copy(root, numbering, styles, parts):
    """Edit `root` in place and give `(counts, expected)`: what was written, and the texts the note must hold."""
    body = root.find(W + "body")
    rows, book = numbers(body, numbering, styles)
    found, marks = notes(body, parts)
    gone = {id(p) for p, _, _ in rows if deleted(p)}
    expected = [own_text(p, marks) for p, _, _ in rows]
    counts = {"numbers": 0, "unknown": 0, "notes": len(found)}
    for reference in list(body.iter(W + "footnoteReference", W + "endnoteReference")):
        mark = marks.get((reference.tag, reference.get(W + "id")))
        if mark:
            words = etree.Element(W + "t")
            words.text = mark
            reference.addprevious(words)
        reference.getparent().remove(reference)
    last, stack, group = None, [], 0
    for p, number, spec in rows:
        ppr = p.find(W + "pPr")
        own = ppr.find(W + "numPr") if ppr is not None else None
        if own is not None:
            ppr.remove(own)
        if number:
            _write(p, number)
            counts["unknown" if number.startswith("[number") else "numbers"] += 1
        before = p.getprevious()
        if spec is None:
            blank = not own_text(p).strip() and next(p.iter(A_BLIP), None) is None
            if (id(p) not in gone or own_text(p).strip()) and not (blank and p.getparent() is last):   # a deleted mark with words left is a paragraph
                last = None
            continue
        if any("heading" in (name + (value(style, "name") or "")).lower() or name == "Title" for name, style in book.chain(value(ppr, "pStyle"))):
            last = None
            continue
        if p.getparent() is not last or before is not None and before.tag == W + "tbl":
            stack, last = [], p.getparent()
            group += 1
        while stack and stack[-1] >= spec[1]:
            stack.pop()
        stack.append(spec[1])
        numpr = etree.SubElement(_properties(p), W + "numPr")
        etree.SubElement(numpr, W + "ilvl").set(W + "val", str(len(stack) - 1))
        etree.SubElement(numpr, W + "numId").set(W + "val", str(900_000 + group))      # defined nowhere: a plain bullet to Docling
    end = body.find(W + "sectPr")
    for mark, note in found:
        for n, block in enumerate([b for b in deepcopy(note) if b.tag in (W + "p", W + "tbl")]):
            for node in list(block.iter(W + "drawing", W + "pict", W + "numPr", W + "footnoteRef", W + "endnoteRef")):
                node.getparent().remove(node)
            expected += [own_text(p) for p in ([block] if block.tag == W + "p" else [p for p, _ in paragraphs(block)])]
            if not n:
                if block.tag != W + "p":
                    lead = etree.Element(W + "p")
                    _write(lead, mark)
                    end.addprevious(lead) if end is not None else body.append(lead)
                else:
                    _write(block, mark)
            end.addprevious(block) if end is not None else body.append(block)
    _plain(root)
    for table in root.iter(W + "tbl"):
        _even(table)
    return counts, expected


def letters(text):
    """What a comparison looks at: the letters and digits only."""
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def missing(expected, items):
    """The ordinals of the paragraphs (from 1) whose text the converter's reply does not hold.

    Never a false alarm by form: only letters and digits are compared, over the ends of items, and a formula divides a
    paragraph into parts that are looked for one by one. A text that stands several times has to be there as often."""
    said = []
    for item in items:
        said.append(item.get("text") or "")
        for row in item.get("rows") or ():
            said += [cell["text"] if isinstance(cell, dict) else str(cell or "") for cell in row]
    held = letters("".join(said))
    lost, wanted, astray, at = [], {}, set(), 0
    for n, text in enumerate(expected, 1):
        for part in map(letters, text.split(MATH_BREAK)):
            if part:
                wanted.setdefault(part, []).append(n)
                here = held.find(part, at, at + len(part) + 4096)      # nearly always right after the one before
                if here < 0:
                    astray.add(part)
                else:
                    at = here + len(part)
    for part in astray:
        lost += wanted[part][held.count(part):]
    return sorted(set(lost))
