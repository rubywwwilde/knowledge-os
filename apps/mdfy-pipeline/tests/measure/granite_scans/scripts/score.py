"""Score readers against reference texts. argv: pages_dir run.json...  -> prints table, writes scores.json beside first run."""
import json, re, sys, unicodedata
from collections import Counter
from pathlib import Path

pages = Path(sys.argv[1])
HOMO = str.maketrans("AaBCcEeHKkMOoPpTXxYyIi", "АаВСсЕеНКкМОоРрТХхУуІі")  # Latin -> Cyrillic look-alikes


def norm(md):
    t = unicodedata.normalize("NFC", md)
    t = re.sub(r"^\s*\|?[-:| ]+\|\s*$", " ", t, flags=re.M)  # table rule rows
    t = re.sub(r"[|#*_`]", " ", t)
    t = t.replace("№", "No")
    return re.sub(r"\s+", " ", t).strip()


def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def words(t):
    return re.findall(r"\w+(?:[.@-]\w+)*", t.lower())


def table_cells(md):
    rows = [r for r in md.splitlines() if r.strip().startswith("|") and not re.match(r"^\s*\|[-:| ]+\|\s*$", r)]
    return [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]


out = {}
for run in sys.argv[2:]:
    d = json.loads(Path(run).read_text())
    label = Path(run).stem
    for name, p in d["pages"].items():
        ref_raw = (pages / f"{name}.txt").read_text(encoding="utf-8")
        ref, hyp = norm(ref_raw), norm(p["markdown"])
        if not ref:
            out.setdefault(name, {})[label] = {"output_chars": len(hyp), "output": hyp[:200], "seconds": p["seconds"]}; continue
        # order-free CER is not meaningful; use reading-order CER, plus bag-of-words
        cer = lev(hyp, ref) / len(ref)
        rw, hw = Counter(words(ref)), Counter(words(hyp))
        hit = sum((rw & hw).values())
        fold = lambda c: Counter(w.translate(HOMO) for w in c.elements())
        homo = sum((fold(rw) & fold(hw)).values()) - hit  # words right only after folding Latin look-alikes
        row_missed = sorted((rw - hw).elements()); row_extra = sorted((hw - rw).elements())
        row = {"cer_pct": round(100 * cer, 1), "words_found": f"{hit}/{sum(rw.values())}",
               "word_recall_pct": round(100 * hit / sum(rw.values()), 1),
               "word_precision_pct": round(100 * hit / max(1, sum(hw.values())), 1),
               "lookalike_words": homo, "seconds": p["seconds"], "missed": row_missed, "extra": row_extra}
        KK = set("әғқңөұүһіӘҒҚҢӨҰҮҺІ")
        kkw = Counter({w: n for w, n in rw.items() if KK & set(w)})
        if kkw:
            row["kk_words_kept"] = f"{sum((kkw & hw).values())}/{sum(kkw.values())}"
            rl = Counter(c for c in ref.lower() if c in KK); hl = Counter(c for c in hyp.lower() if c in KK)
            row["kk_letters_kept"] = f"{sum((rl & hl).values())}/{sum(rl.values())}"
        if name == "ru-table":
            got = table_cells(p["markdown"])
            ref_rows = [["No", "Статья расходов", "План, тенге", "Факт, тенге"], ["1", "Аренда склада", "1 200 000", "1 180 000"],
                        ["2", "Оборудование", "2 500 000", "2 640 000"], ["3", "Транспорт", "320 000", "295 500"],
                        ["4", "Связь и интернет", "48 000", "48 000"], ["5", "Обучение сотрудников", "150 000", "0"],
                        ["", "Итого", "4 218 000", "4 163 500"]]
            ok = sum(1 for r, rr in zip(got, ref_rows) for c, rc in zip(r, rr) if c.replace("№", "No") == rc)
            row["table_cells_exact"] = f"{ok}/28"; row["table_shape"] = f"{len(got)}x{len(got[0]) if got else 0}"
        out.setdefault(name, {})[label] = row
    out.setdefault("_runs", {})[label] = {k: v for k, v in d.items() if k != "pages"}
print(json.dumps(out, ensure_ascii=False, indent=1))
