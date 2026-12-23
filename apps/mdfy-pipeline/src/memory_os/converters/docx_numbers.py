"""What a reader of a Word file sees and the file does not hold as text: the numbers of its paragraphs (SPEC-337).

Word keeps "1.2." and "a)" outside the text: a paragraph names a list and a level, and the program counts. The rules are
those of ECMA-376 part 1, 17.9, and where Word departs from them those Microsoft publishes for Word (MS-OI29500, 17.9;
MS-DOC, "Determining Level Number of a Paragraph").

Standard library only, and only what both element trees offer: the converter calls it with lxml, the citation worker, which runs
this file by its path, with `xml.etree`."""

import re

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
MATH = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
UNKNOWN = "[number not shown]"      # what stands where the file has a number that is not worked out here
MATH_BREAK = "\x00"
MAX_NUMBER, MAX_TEMPLATE, MAX_CHAIN = 32_767, 255, 50
RUSSIAN = "абвгдежзиклмнопрстуфхцчшщэюя"
ROMAN = [(1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"),
         (5, "v"), (4, "iv"), (1, "i")]
SIGNS = {"\u2713", "\u2714", "\u2717", "\u2718"}     # bullets that say something, as in a PDF's list (SPEC-336)


def value(node, name):
    child = node.find(W + name) if node is not None else None
    return child.get(W + "val") if child is not None else None


def whole(text, default=None):
    return int(text) if text and re.fullmatch(r"[0-9]{1,9}", text) else default


def started(node, name="start"):
    """The first number of a level: 0 where the file says none (17.9.25), and out of every format's reach where it says no number."""
    given = value(node, name)
    return 0 if given is None else whole(given, MAX_NUMBER + 1)


def _roman(n):
    out = ""
    for size, sign in ROMAN:
        out += sign * (n // size)
        n %= size
    return out


def _letters(n):
    return chr(97 + (n - 1) % 26) * ((n - 1) // 26 + 1)


# format: how a count is written, and the last count that is written so
FORMATS = {
    "decimal": (str, 0, MAX_NUMBER), "decimalZero": (lambda n: f"{n:02d}", 0, MAX_NUMBER), "none": (lambda n: "", 0, 10 ** 9),
    "lowerRoman": (_roman, 1, 3999), "upperRoman": (lambda n: _roman(n).upper(), 1, 3999),
    "lowerLetter": (_letters, 1, 780), "upperLetter": (lambda n: _letters(n).upper(), 1, 780),
    "russianLower": (lambda n: RUSSIAN[n - 1], 1, 28), "russianUpper": (lambda n: RUSSIAN[n - 1].upper(), 1, 28),
}


class Numbering:
    def __init__(self, numbering, styles):
        self.styles, self.abstracts, self.nums = {}, {}, {}
        self.default = None
        for style in styles.iter(W + "style") if styles is not None else ():
            self.styles.setdefault(style.get(W + "styleId"), style)
            if style.get(W + "type") == "paragraph" and style.get(W + "default") in ("1", "true", "on"):
                self.default = style.get(W + "styleId")
        for node in numbering if numbering is not None else ():
            if node.tag == W + "abstractNum":
                self.abstracts.setdefault(node.get(W + "abstractNumId"), node)
            elif node.tag == W + "num":
                self.nums.setdefault(node.get(W + "numId"), node)
        self.counts, self.met = {}, set()
        self._styled, self._read = {}, {}

    def chain(self, style):
        seen = set()
        while style in self.styles and style not in seen and len(seen) < MAX_CHAIN:
            seen.add(style)
            yield style, self.styles[style]
            style = value(self.styles[style], "basedOn")

    def _of_style(self, style):
        """`(numId, level)` a style gives. The level is the one that names the style (17.9.23), else the style's own `ilvl`."""
        if style not in self._styled:
            rows = [(name, node.find(f"{W}pPr/{W}numPr")) for name, node in self.chain(style)]
            number = next((value(n, "numId") for _, n in rows if value(n, "numId") is not None), None)
            named = {value(node, "pStyle"): n for n, node in self.levels(number)[0].items()} if number in self.nums else {}
            level = next((named[name] if name in named else whole(value(n, "ilvl")) for name, n in rows
                          if name in named or value(n, "ilvl") is not None), None)
            self._styled[style] = number, level
        return self._styled[style]

    def _hides(self, style, own=None):
        """Whether hidden text is on for a mark or run: its own `vanish`, else the one of its style or of the style that style is based on."""
        for look in (own, *(node.find(W + "rPr") for _, node in self.chain(style))):
            found = look.find(W + "vanish") if look is not None else None
            if found is not None:
                return found.get(W + "val") not in ("0", "false", "off")
        return False

    def hidden(self, p):
        """Whether the paragraph is hidden as a whole: its mark and every run of it (Word does not count it while hidden text is off).
        Known from how Word works, not from a run of Word here. A paragraph whose mark alone is hidden still counts."""
        ppr = p.find(W + "pPr")
        base = value(ppr, "pStyle") or self.default
        if not self._hides(base, ppr.find(W + "rPr") if ppr is not None else None):
            return False
        runs = [r for r in p.iter(W + "r") if not any(a.tag in (W + "del", W + "moveFrom") for a in r.iterancestors())]
        return bool(runs) and all(self._hides(value(r.find(W + "rPr"), "rStyle") or base, r.find(W + "rPr")) for r in runs)

    def of(self, p):
        """`(numId, level)` of a paragraph, or None. Its own `numPr` goes before its style's."""
        ppr = p.find(W + "pPr")
        own = ppr.find(W + "numPr") if ppr is not None else None
        number, level = self._of_style(value(ppr, "pStyle") or self.default)
        if value(own, "numId") is not None:
            level = level if number == value(own, "numId") else None
            number = value(own, "numId")
        if value(own, "ilvl") is not None:
            level = whole(value(own, "ilvl"), 0)
        return (number, min(level or 0, 8)) if number not in (None, "0") and number in self.nums else None

    def levels(self, number):
        """The levels of a list and its definition's key. `numStyleLink` leads to the definition that holds them (17.9.21)."""
        if number not in self._read:
            at, key = number, None
            for _ in range(MAX_CHAIN):
                key = value(self.nums.get(at), "abstractNumId")
                link = value(self.abstracts.get(key), "numStyleLink")
                style = self.styles.get(link)
                if style is None:
                    break
                at = value(style.find(f"{W}pPr/{W}numPr"), "numId")
            base = self.abstracts.get(key)
            levels = {whole(x.get(W + "ilvl"), -1): x for x in (base.findall(W + "lvl") if base is not None else ())}
            restarts = {n: whole(value(x, "lvlRestart")) for n, x in levels.items()}   # Word: only the definition's own
            begins = {n: started(x) for n, x in levels.items()}                         # the same
            starts = {}
            for over in self.nums[number].findall(W + "lvlOverride"):
                n = whole(over.get(W + "ilvl"), -1)
                if over.find(W + "lvl") is not None:
                    levels[n] = over.find(W + "lvl")
                starts[n] = started(over, "startOverride") if value(over, "startOverride") is not None else None
            self._read[number] = levels, key, restarts, starts, begins
        return self._read[number]

    def next(self, number, level):
        """The number of the next paragraph of a list as it is shown: "" for none, `UNKNOWN` where it is not known."""
        levels, key, restarts, starts, begins = self.levels(number)
        at = levels.get(level)
        if at is None:
            return ""
        counts = self.counts.setdefault(key, {})        # lists that share a definition share its count
        over = starts.get(level)
        if level not in counts or over is not None and (number, level) not in self.met:
            counts[level] = over if over is not None else begins.get(level, 0)
        else:
            counts[level] += 1
        self.met.add((number, level))
        for deeper in range(level + 1, 9):
            after = restarts.get(deeper)
            if after is None or level < after:
                counts.pop(deeper, None)
        text = value(at, "lvlText") or ""
        if value(at, "numFmt") == "bullet":
            return text if text in SIGNS else ""
        if len(text) > MAX_TEMPLATE:
            return UNKNOWN
        legal = at.find(W + "isLgl")
        legal = legal is not None and legal.get(W + "val") not in ("0", "false", "off")
        known = True

        def fill(match):
            nonlocal known
            n = int(match.group(1)) - 1
            if n > level:
                return ""                               # 17.9.11: a level below its own is not referred to
            node = levels.get(n)
            count = counts.get(n)
            if count is None:                           # no paragraph of that level yet: its first number
                count = starts.get(n) if starts.get(n) is not None else begins.get(n, 0)
            other = node is not None and node.find(MC + "AlternateContent") is not None    # a format of a later Word
            write, least, most = FORMATS.get("decimal" if legal and value(node, "numFmt") != "none" else "other" if other else value(node, "numFmt") or "decimal",
                                             (None, 1, 0))
            if not least <= count <= most:
                known = False
                return ""
            return write(count)

        text = re.sub(r"%([1-9])", fill, text).strip()
        return text if known else UNKNOWN


def _covered(cell):
    merge = cell.find(f"{W}tcPr/{W}vMerge")
    return merge is not None and merge.get(W + "val") != "restart"


def paragraphs(node, boxed=False):
    """`(paragraph, in a text box)` in the order of the file. The copy of a box for old programs and text moved away are left out,
    a cell that is merged into the one above it and a row that was deleted: Word shows none of them."""
    for child in node:
        if (child.tag in (MC + "Fallback", W + "moveFrom") or child.tag == W + "tc" and _covered(child)
                or child.tag == W + "tr" and child.find(f"{W}trPr/{W}del") is not None):
            continue
        if child.tag == W + "p":
            yield child, boxed
        yield from paragraphs(child, boxed or child.tag == W + "txbxContent")


def shown(node):
    """The leaves of a paragraph that Word shows, without those of a text box in it and without what was deleted or moved away."""
    for child in node:
        if child.tag in (MC + "Fallback", W + "moveFrom", W + "del", W + "txbxContent", W + "pPr"):
            continue
        yield child
        if child.tag not in (MATH + "oMath", MATH + "oMathPara"):
            yield from shown(child)


def own_text(p, marks={}):
    """A paragraph's text as Word shows it. A formula is one `MATH_BREAK`."""
    out = []
    for node in shown(p):
        tag = node.tag
        if tag == W + "t":
            out.append(node.text or "")
        elif tag in (W + "footnoteReference", W + "endnoteReference"):
            out.append(marks.get((tag, node.get(W + "id")), ""))
        else:
            out.append({W + "tab": "\t", W + "ptab": "\t", W + "br": "\n", W + "cr": "\n", W + "noBreakHyphen": "-",
                        MATH + "oMath": MATH_BREAK, MATH + "oMathPara": MATH_BREAK}.get(tag, ""))
    return "".join(out)


def deleted(p):
    return p.find(f"{W}pPr/{W}rPr/{W}del") is not None or p.find(f"{W}pPr/{W}rPr/{W}moveFrom") is not None


def numbers(root, numbering, styles):
    """`[(paragraph, its number, (list, level) or None)]` for every paragraph of the document's body."""
    book, rows = Numbering(numbering, styles), []
    for p, boxed in paragraphs(root):
        spec = None if deleted(p) or book.hidden(p) else book.of(p)
        if spec is None:
            rows.append((p, "", None))
        elif boxed:         # Word counts a box apart, and where its count stands is not known here
            fmt = value(book.levels(spec[0])[0].get(spec[1]), "numFmt")
            rows.append((p, "" if fmt in ("bullet", "none") else UNKNOWN, spec))
        else:
            rows.append((p, book.next(*spec), spec))
    return rows, book


def notes(root, parts):
    """The foot and end notes the body refers to, in its order: `([(mark, note)], {(reference tag, id): mark})`. `parts` holds the
    roots of the parts by kind."""
    found, marks = [], {}
    for kind, sign in (("footnote", ""), ("endnote", "e")):
        rows = {n.get(W + "id"): n for n in parts[kind].findall(W + kind)} if parts.get(kind) is not None else {}
        for p, _ in paragraphs(root):
            for ref in shown(p):
                key = (ref.tag, ref.get(W + "id"))
                if ref.tag == f"{W}{kind}Reference" and key not in marks and key[1] in rows:
                    marks[key] = f"[^{sign}{sum(k[0] == ref.tag for k in marks) + 1}]"
                    found.append((marks[key], rows[key[1]]))
    return found, marks
