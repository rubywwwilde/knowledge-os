"""The four invented large files of SPEC-095 AC-22 (amendment of 2026-12-09), and the planted facts each carries.

Usage: python3 -B scenarios/spec095_size_files.py NEW_DIRECTORY
Writes L1.md, L2.md, L3.md, L4.docx and facts.json (6 facts a file, at least 2 in the last third, listed before the run).
Standard library only; every name, number and place is invented. Nothing here calls a model."""

import json
import random
import sys
import zipfile
from pathlib import Path

CREW = ["Mara", "Tolen", "Ines", "Orsa", "Bram", "Keld"]
TOPICS = ["the harbour lamps", "the ferry timetable", "the net repairs", "the ice report", "the pilot boat", "the quay cranes"]


def turn(rng, n, stamp):
    who, topic = rng.choice(CREW), rng.choice(TOPICS)
    text = f"{who}: We went over {topic} again; the crew noted item {n} and asked for a second look next week. " * 2
    return f"**[{stamp}]** {text.strip()}"


def transcript(seed, blank, facts, turns=420):
    rng = random.Random(seed)
    planted = {n: f for n, f in zip(sorted(rng.sample(range(10, turns - 1), len(facts) - 2)) + [turns - 40, turns - 8], facts)}
    out = ["# Harbour committee, invented minutes\n"]
    for n in range(turns):
        line = turn(rng, n, f"{n // 60:02d}:{n % 60:02d}")
        if n in planted:
            line += f" Mara: {planted[n]}"
        out.append(line)
    return ("\n\n" if blank else "\n").join(out) + "\n"


def fact_set(tag):
    return [f"Fact {tag}-{i}: the {w} was set at {v} units on day {d}." for i, (w, v, d) in
            enumerate([("lamp budget", 41, 3), ("berth fee", 17, 9), ("crane limit", 63, 12), ("net order", 28, 20),
                       ("ice margin", 54, 31), ("ferry delay", 76, 40)], 1)]


def russian_report(facts, chapters=16):
    rng = random.Random(7)
    out = ["# Отчёт о порте, вымышленный\n"]
    placed = {chapters - 1: facts[4:], 2: facts[:2], 6: facts[2:4]}
    for c in range(1, chapters + 1):
        out.append(f"\n## Глава {c}. Работы на причале {c}\n")
        for p in range(18):
            out.append(f"Абзац {c}.{p}: бригада проверила огни причала, записала замеры и передала их дежурному по порту. " * 3 + "\n")
        out.append("- первый пункт списка\n- второй пункт списка\n- третий пункт списка\n")
        for fact in placed.get(c, []):
            out.append(f"{fact}\n")
        rows = 6 if c != 3 else 220                                  # chapter 3 holds the one table over 10,000 characters
        out.append("\n| Номер | Участок | Замер | Примечание |\n|---|---|---|---|")
        out.extend(f"| {i} | участок {rng.randint(1, 9)} | {rng.randint(10, 99)} | замер записан дежурным по порту |" for i in range(rows))
        out.append("")
    return "\n".join(out) + "\n"


def docx(path, facts, chapters=40):
    def para(text, style=None):
        props = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        return f"<w:p>{props}<w:r><w:t xml:space=\"preserve\">{text}</w:t></w:r></w:p>"
    body = [para("Harbour handbook, invented", "Title")]
    placed = {5: facts[:1], 12: facts[1:2], 20: facts[2:3], 30: facts[3:4], chapters - 3: facts[4:5], chapters - 1: facts[5:]}
    for c in range(1, chapters + 1):
        body.append(para(f"Chapter {c}", "Heading1"))
        for p in range(12):
            body.append(para(f"Paragraph {c}.{p}: the crew checked the quay lamps, wrote down the readings and handed them to the duty officer. " * 3))
        for item in ("first list item", "second list item"):
            body.append(para(item, "ListParagraph"))
        for fact in placed.get(c, []):
            body.append(para(fact))
        cells = "".join(f"<w:tc><w:p><w:r><w:t>{v}</w:t></w:r></w:p></w:tc>" for v in (f"row {c}", "lamp", str(c * 3)))
        body.append(f"<w:tbl><w:tr>{cells}</w:tr><w:tr>{cells}</w:tr></w:tbl>")
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w='
                '"http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + "".join(body) + "</w:body></w:document>")
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
              + "".join(f'<w:style w:type="paragraph" w:styleId="{i}"><w:name w:val="{n}"/></w:style>' for i, n in
                        (("Title", "Title"), ("Heading1", "heading 1"), ("ListParagraph", "List Paragraph"))) + "</w:styles>")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                   '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", styles)


def main(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    facts = {tag: fact_set(tag) for tag in ("L1", "L2", "L3", "L4")}
    (folder / "L1.md").write_text(transcript(1, True, facts["L1"]), encoding="utf-8")
    (folder / "L2.md").write_text(transcript(2, False, facts["L2"]), encoding="utf-8")
    (folder / "L3.md").write_text(russian_report(facts["L3"]), encoding="utf-8")
    docx(folder / "L4.docx", facts["L4"])
    (folder / "facts.json").write_text(json.dumps(facts, indent=1, ensure_ascii=False), encoding="utf-8")
    for name in ("L1.md", "L2.md", "L3.md", "L4.docx"):
        print(name, (folder / name).stat().st_size)


if __name__ == "__main__":
    main(sys.argv[1])
