"""Replay the citations of saved answers through the product's own `memory_os.citation.preview`, with no model, network or server
(SPEC-325, AC-8, AC-7). The ground truth is the line of the cited passage itself, never the claim. A repeatable regression.

It reads a folder of saved evidence, passed as an option and never copied here: `loss/ledger.json`, `operator/<channel>/results`,
`operator/private/observer`, the stopped store `operator/stand/data/mdfy-pipeline/door.sqlite3` (the notes) and
`operator/stand/blobs/` (the originals). Every text in it is invented.

  env -u OPENAI_API_KEY -u OPENROUTER_API_KEY -u OPENCODE_API_KEY uv run --locked python -B scenarios/replay_navigation.py \
      --evidence PATH_TO_THE_SAVED_EVIDENCE_FOLDER

It prints one JSON object and exits 1 when a criterion fails: zero landings on a wrong line; every single-line passage and every
rewording at `line` precision on the right line; the multi-line scan passage at `line` or `passage`; the three line-choice probes:
one on the right line and two at `passage`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import unicodedata
from html import unescape
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import pypdfium2 as pdfium  # noqa: E402

from memory_os import citation  # noqa: E402

# Rewordings of the saved statements: other words, other number forms, split and joined claims. The cited passage stays the truth.
REWORD = {
    ("Q01", "s1"): [("prefix", "Согласно плану работ, в проекте «Лазурит» Мария проверяет запасы воды."),
                    ("suffix", "В проекте «Лазурит» Мария проверяет запасы воды, как указано в плане."),
                    ("inflect", "Проверка запасов воды в проекте «Лазурит» поручена Марии."),
                    ("joined", "В проекте «Лазурит» Мария проверяет запасы воды до 15 февраля.")],
    ("Q01", "s2"): [("prefix", "Согласно плану, проверка запасов воды в проекте «Лазурит» должна быть проведена до 15 февраля."),
                    ("numfmt", "Проверка запасов воды в проекте «Лазурит» должна быть проведена до 15.02."),
                    ("inflect", "Марии нужно проверить запасы воды до 15 февраля.")],
    ("Q02", "s1"): [("prefix", "Согласно разделу о снабжении, для полива в проекте «Лазурит» заказано 42 ёмкости."),
                    ("numfmt", "Для полива в проекте «Лазурит» заказано сорок две ёмкости."), ("inflect", "Для полива заказали 42 ёмкости."),
                    ("split1", "Для полива в проекте «Лазурит» сделан заказ."), ("split2", "Заказано 42 ёмкости.")],
    ("Q03", "s1"): [("prefix", "В журнале наблюдений записано, что проверка теплицы назначена на 17 января."),
                    ("numfmt", "Проверка теплицы назначена на 17.01."), ("inflect", "Теплицу проверят 17 января.")],
    ("Q05", "s1"): [("prefix", "Согласно плану отгрузки, Иван отвечает за доставку по проекту «Сапфир»."),
                    ("suffix", "Иван отвечает за доставку по проекту «Сапфир», других ответственных не названо."),
                    ("inflect", "За доставку по проекту «Сапфир» отвечает Иван."), ("inflect2", "Доставка поручена Ивану.")],
    ("Q06", "s1"): [("prefix", "По плану отгрузки Мария передаёт восемь ящиков к 23 марта."),
                    ("numfmt", "Мария передаёт 8 ящиков к 23.03."), ("numfmt2", "Мария передаёт восемь ящиков к 23.03."),
                    ("inflect", "Восемь ящиков передаст Мария к 23 марта."), ("split1", "Мария передаёт восемь ящиков."),
                    ("split2", "Передача ящиков назначена к 23 марта.")],
    ("Q10", "s1"): [("numfmt", "В проекте «Лазурит» Мария проверяет запасы воды до 15.02."),
                    ("split1", "В проекте «Лазурит» Мария проверяет запасы воды."), ("split2", "Срок проверки запасов воды — до 15 февраля."),
                    ("inflect", "Марии из проекта «Лазурит» поручено проверить запасы воды до 15 февраля.")],
    ("Q10", "s2"): [("numfmt", "В проекте «Сапфир» Мария передаёт 8 ящиков к 23.03."),
                    ("joined", "В проекте «Лазурит» Мария проверяет запасы воды до 15 февраля, а в проекте «Сапфир» Мария передаёт "
                               "восемь ящиков к 23 марта."),
                    ("inflect", "В «Сапфире» восемь ящиков передаёт Мария к 23 марта.")],
    ("Q11", "s1"): [("suffix", "Мария передаёт восемь ящиков к 23 марта, так записано в плане отгрузки проекта «Сапфир»."),
                    ("numfmt", "В плане отгрузки проекта «Сапфир» указано, что Мария передаёт 8 ящиков к 23.03."),
                    ("joined", "В плане отгрузки проекта «Сапфир» указано, что Мария передаёт восемь ящиков к 23 марта, а Иван отвечает "
                               "за доставку.")],
    ("Q11", "s2"): [("inflect", "Ответственным за доставку по плану «Сапфира» назначен Иван.")],
}
# A joined statement cites the passage of the pair it joins as well: the words that find that other passage.
JOINED_EXTRA = {("Q01", "s1"): [], ("Q10", "s2"): ["Мария проверяет запасы"], ("Q11", "s1"): ["Иван отвечает"]}
TARGET_LINE = {
    "Мария проверяет запасы воды до 15 февраля.": "Мария проверяет запасы воды до 15 февраля.",
    "Для полива заказано 42 ёмкости.": "Для полива заказано 42 ёмкости.",
    "Проверка теплицы назначена на 17 января.": "Проверка теплицы назначена на 17 января.",
    "Иван отвечает за доставку.": "Иван отвечает за доставку.",
    "Мария передаёт восемь ящиков к 23 марта.": "Мария передаёт восемь ящиков к 23 марта.",
}
# The scan line's box read by hand from the original raster: pixels 124,756,1560,844 of the 1680 x 2380 raster of a 420 x 595 pt page.
SCAN_BOX_PX, SCAN_RASTER = (124, 756, 1560, 844), (1680, 2380)
PROBES = [("Теплицу осмотрят в январе.", "Проверка теплицы"), ("Садовник записал по-казахски, что в саду двенадцать деревьев.", "Жасыл"),
          ("В саду растут яблони.", None)]


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", unescape(text))).strip()


def load(path: Path):
    return json.loads(path.read_text())


def notes(evidence: Path) -> dict[str, dict]:
    db = sqlite3.connect((evidence / "operator/stand/data/mdfy-pipeline/door.sqlite3").as_uri() + "?mode=ro&immutable=1", uri=True)
    db.row_factory = sqlite3.Row
    out = {}
    for row in db.execute("select sha256, note, note_sha256, epoch from items"):
        markdown = json.loads(row["note"])["markdown"].encode()
        assert hashlib.sha256(markdown).hexdigest() == row["note_sha256"]
        out["sha256:" + row["note_sha256"]] = {"markdown": markdown, "source": "sha256:" + row["sha256"]}
    db.close()
    return out


def docx_paragraphs(data: bytes) -> list[str]:
    with ZipFile(BytesIO(data)) as package:
        xml = package.read("word/document.xml").decode("utf-8-sig")
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    return ["".join((r.text or "") for r in node.iter(w + "t")) for node in ElementTree.fromstring(xml).find(w + "body").iter(w + "p")]


def native_box(data: bytes, line: str):
    found = []
    with pdfium.PdfDocument(data) as doc:
        for number in range(1, len(doc) + 1):
            page = doc[number - 1]
            layer = page.get_textpage()
            count = layer.count_chars()
            text = layer.get_text_range(0, count) if count else ""
            flat = unicodedata.normalize("NFC", text)
            start = flat.find(line)
            while start >= 0:
                boxes = [layer.get_charbox(i) for i in range(start, start + len(line)) if not text[i].isspace()]
                x, _, _, y = page.get_bbox()
                found.append((number, (min(b[0] for b in boxes) - x, y - max(b[3] for b in boxes), max(b[2] for b in boxes) - x,
                                       y - min(b[1] for b in boxes))))
                start = flat.find(line, start + 1)
            layer.close()
            page.close()
    assert len(found) <= 1, found
    return found[0] if found else None


def iou(a, b) -> float:
    ix, iy = max(0.0, min(a[2], b[2]) - max(a[0], b[0])), max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - ix * iy
    return ix * iy / union if union else 0.0


def truth(p: dict, data: bytes) -> dict:
    line = next(v for k, v in TARGET_LINE.items() if k in p["_model"])
    if p["kind"] == "docx":
        hits = [i for i, t in enumerate(docx_paragraphs(data), 1) if norm(t) == norm(line)]
        assert len(hits) == 1, hits
        return {"kind": "paragraph", "paragraph": hits[0]}
    native = native_box(data, line)
    if native:
        return {"kind": "page", "page": native[0], "box": native[1]}
    scale = SCAN_RASTER[0] / 420.0
    return {"kind": "page", "page": 1, "box": tuple(v / scale for v in SCAN_BOX_PX)}


def box_of(b: dict):
    return (b["left"], b["top"], b["right"], b["bottom"])


def judge(result: dict, gt: dict) -> str:
    """`exact`: the right line at line precision; `passage`: the union of the passage's own lines holds the line; `wrong`."""
    if result.get("kind") == "passage":
        return "unlocated"
    if gt["kind"] == "paragraph":
        first, last = result["paragraph"], result.get("last", result["paragraph"])
        right = first <= gt["paragraph"] <= last
    else:
        box = box_of(result["bbox"])
        right = result["number"] == gt["page"] and (iou(box, gt["box"]) >= 0.5 if result.get("precision") == "line" else
                                                    box[0] <= gt["box"][0] + 1 and box[1] <= gt["box"][1] + 1 and
                                                    box[2] >= gt["box"][2] - 1 and box[3] >= gt["box"][3] - 1)
    if not right:
        return "wrong"
    return "exact" if result.get("precision") == "line" else result.get("precision", "wrong")


def request(p: dict, claim: str, note: bytes) -> dict:
    source = note[p["range"]["offset"]:p["range"]["offset"] + p["range"]["bytes"]].decode("utf-8")
    return {"kind": p["kind"], "claim": claim, "source": source, "choice": None, "page": p.get("page"), "inspect": False,
            "context": p["context"], "frames": None, "sourceRange": p.get("sourceRange"), "locations": p.get("locations") or []}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--evidence", required=True, type=Path, help="the folder of saved evidence")
    evidence = parser.parse_args().evidence
    ledger = load(evidence / "loss/ledger.json")
    store = notes(evidence)
    originals: dict[str, bytes] = {}

    def original(content_id: str) -> bytes:
        if content_id not in originals:
            digest = content_id.split(":", 1)[1]
            data = (evidence / "operator/stand/blobs" / digest).read_bytes()
            assert hashlib.sha256(data).hexdigest() == digest
            originals[content_id] = data
        return originals[content_id]

    def land(p, claim):
        note = store[p["note"]["contentId"]]["markdown"]
        out = citation.preview(request(p, claim, note), original(p["contentId"]))
        out.pop("data", None)
        for key in ("text", "before", "after"):
            out.pop(key, None)
        return out

    tally = {"occurrences": {}, "rewordings": {}}
    wrong: list = []
    seen_reword = set()
    scan = None
    for s in ledger["slots"]:
        if s.get("grade") == "unmeasured" or not s.get("writer"):
            continue
        raw = load(evidence / "operator" / s["raw"])
        passages = [dict(p, _model=p.get("sentText", p["text"])) for p in raw["answer"]["answer"]["passages"]]
        for st in raw["answer"]["answer"]["statements"]:
            for n in st["cites"]:
                p = passages[n - 1]
                if p["kind"] == "media":
                    continue
                assert store[p["note"]["contentId"]]["source"] == p["contentId"]
                gt = truth(p, original(p["contentId"]))
                result = land(p, st["text"])
                verdict = judge(result, gt)
                key = f"{verdict}:{result.get('lineChoice')}"
                tally["occurrences"][key] = tally["occurrences"].get(key, 0) + 1
                if verdict == "wrong":
                    wrong.append(("occurrence", s["position"], st["id"], n))
                if "Проверка теплицы" in p["_model"]:
                    scan = p
                if (s["question"], st["id"], n) in seen_reword:
                    continue
                seen_reword.add((s["question"], st["id"], n))
                for label, text in REWORD.get((s["question"], st["id"]), []):
                    cited = [p]
                    if label == "joined":
                        cited += [q for q in passages for needle in JOINED_EXTRA[(s["question"], st["id"])] if needle in q["_model"]]
                    for q in cited:
                        verdict = judge(land(q, text), truth(q, original(q["contentId"])))
                        tally["rewordings"][verdict] = tally["rewordings"].get(verdict, 0) + 1
                        if verdict == "wrong":
                            wrong.append(("reworded", s["question"], st["id"], text))

    probes = []
    if scan:
        note = store[scan["note"]["contentId"]]["markdown"]
        source = note[scan["range"]["offset"]:scan["range"]["offset"] + scan["range"]["bytes"]].decode("utf-8")
        lines = [t for _, _, t in citation.content_lines(source)]
        for claim, expect in PROBES:
            result = land(scan, claim)
            chosen = None
            if result.get("precision") == "line":
                chosen = next((i for i, t in enumerate(lines) if expect and t.startswith(expect)), None)
            probes.append({"precision": result.get("precision"), "lineChoice": result.get("lineChoice"), "expected": expect, "right": chosen is not None})

    problems = []
    if wrong:
        problems.append(f"wrong landings: {wrong}")
    single = tally["occurrences"].get("exact:single", 0)
    if sum(tally["occurrences"].values()) != 20 or single != 18:
        problems.append(f"occurrences: {tally['occurrences']}, expected 20 with the 18 single-line ones at line precision")
    if sum(tally["rewordings"].values()) != 38 or tally["rewordings"].get("exact", 0) != 38:
        problems.append(f"rewordings not all at line precision: {tally['rewordings']}")
    if [p["precision"] for p in probes].count("passage") != 2 or sum(p["right"] for p in probes) != 1:
        problems.append(f"line-choice probes: {probes}")
    print(json.dumps({"occurrences": tally["occurrences"], "rewordings": tally["rewordings"], "probes": probes, "wrong": wrong,
                      "problems": problems}, ensure_ascii=False, indent=1))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
