"""Scores of SPEC-115 part 8: the first measurement's scores (CER, word recall, exact cells, look-alikes, Kazakh words and
letters) plus substitutions, the guard of part 5, the Kazakh rule of part 3 step 2 and bars B1 to B10.
argv: pages_dir runs_dir logs_dir out_json     (reads ocr-current-N.json, granite-fine-N.json, granite-auto-N.json, *.time)"""
import difflib, json, re, statistics, sys, unicodedata
from collections import Counter
from pathlib import Path

PAGES, RUNS, LOGS, OUT = (Path(a) for a in sys.argv[1:5])
META = json.loads((PAGES / "meta.json").read_text(encoding="utf-8"))["pages"]
KKLINES, TABLES, EXPECTED_KK = META["kk_lines"], META["tables"], set(META["expected_kazakh_bearing"])
WRD = re.compile(r"[^\W_]+", re.U)
HOMO = str.maketrans("AaBCcEeHKkMOoPpTXxYyIi", "АаВСсЕеНКкМОоРрТХхУуІі")  # Latin -> Cyrillic look-alikes (as score.py)
SKEL = str.maketrans("аеорсухкмтвніј", "aeopcyxkmtbhij")  # part 5: Cyrillic look-alikes -> Latin
KKL = set("әғқңөұүһіӘҒҚҢӨҰҮҺІ"); KKONLY = set("әғқңөұүһ")
CYR = re.compile(r"[Ѐ-ԯ]")
ROUNDS = (1, 2)


def norm(md):  # as score.py
    t = unicodedata.normalize("NFC", md)
    t = re.sub(r"<!--.*?-->", " ", t)
    t = re.sub(r"^\s*\|?[-:| ]+\|\s*$", " ", t, flags=re.M)
    t = re.sub(r"[|#*_`]", " ", t).replace("№", "No")
    return re.sub(r"\s+", " ", t).strip()


def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def words_score(t): return re.findall(r"\w+(?:[.@-]\w+)*", t.lower())  # as score.py
def n_plain(w): return unicodedata.normalize("NFC", w).casefold().replace("ё", "е")
def n_skel(w): return n_plain(w).translate(SKEL)


def table_cells(md):
    rows = [r for r in md.splitlines() if r.strip().startswith("|") and not re.match(r"^\s*\|[-:| ]+\|\s*$", r)]
    return [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]


# ---- load runs ----
def load(prefix, n): return json.loads((RUNS / f"{prefix}-{n}.json").read_text())
ocr = load("ocr-current", 2)["pages"]
G = {"fine": load("granite-fine", 2), "auto": load("granite-auto", 2)}
ref_lines = {p.stem: p.read_text(encoding="utf-8").splitlines() for p in PAGES.glob("*.txt")}
NOTEXT = {"blank", "no-text", "multi-p6"}
KKPAGES_ALL_LINES = {"kk", "kk-small", "kk-ru-mixed"}
GRANITE_PAGES = [k for k in G["fine"]["pages"]]  # pages Granite was run on
SET = [k for k in GRANITE_PAGES if k not in NOTEXT]  # pages with text


def ref_split(name):
    lines = ref_lines[name]; kk = set(KKLINES.get(name, []))
    ru = [l for i, l in enumerate(lines) if i not in kk]; kl = [l for i, l in enumerate(lines) if i in kk]
    return lines, ru, kl


def text_of(reader, name):
    if reader == "ocr-current": return ocr[name]["markdown"]
    return G[reader.split("-")[1]]["pages"][name]["route_markdown"]


def recall(refwords, hypwords):
    r, h = Counter(refwords), Counter(hypwords); return sum((r & h).values()), sum(r.values())


def pair_block(hw, rw):
    """Monotone pairing of the words of a replaced block that minimizes the summed edit distance (gaps cost a word's length)."""
    n, m = len(hw), len(rw)
    if n > 30 or m > 30: return []
    D = [[0] * (m + 1) for _ in range(n + 1)]; B = [[None] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1): D[i][0] = D[i - 1][0] + len(hw[i - 1]); B[i][0] = "u"
    for j in range(1, m + 1): D[0][j] = D[0][j - 1] + len(rw[j - 1]); B[0][j] = "l"
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            opts = [(D[i - 1][j - 1] + lev(hw[i - 1], rw[j - 1]), "d"), (D[i - 1][j] + len(hw[i - 1]), "u"), (D[i][j - 1] + len(rw[j - 1]), "l")]
            D[i][j], B[i][j] = min(opts)
    out, i, j = [], n, m
    while i or j:
        b = B[i][j]
        if b == "d": out.append((i - 1, j - 1)); i -= 1; j -= 1
        elif b == "u": i -= 1
        else: j -= 1
    return out[::-1]


def substitutions(hyp_words, ref_words):
    """A wrong word of at least 4 letters whose edit distance to its aligned reference word is 3 or more.
    Distances are taken on the skeletons (look-alike letters folded), so a look-alike or a lost mark is not a substitution."""
    hs, rs = [n_skel(w) for w in hyp_words], [n_skel(w) for w in ref_words]
    sm = difflib.SequenceMatcher(None, hs, rs, autojunk=False); found = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "replace": continue
        for a, b in pair_block(hs[i1:i2], rs[j1:j2]):
            i, j = i1 + a, j1 + b; d = lev(hs[i], rs[j])
            if sum(c.isalpha() for c in hs[i]) >= 4 and d >= 3: found.append((i, hyp_words[i], ref_words[j], d))
    return found


def disagreements(gw, ow):
    """Part 5, step 3: indexes of Granite words inside a replaced span of at most 3 words on each side (spacing-only spans excluded)."""
    gs, os_ = [n_skel(w) for w in gw], [n_skel(w) for w in ow]
    sm = difflib.SequenceMatcher(None, gs, os_, autojunk=False); dis = {}
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "replace" and i2 - i1 <= 3 and j2 - j1 <= 3:
            if "".join(gs[i1:i2]) == "".join(os_[j1:j2]): continue
            for i in range(i1, i2): dis[i] = ow[j1:j2]
    return dis


# ---- Kazakh rule (part 3 step 2) ----
def kazakh_counts(text):
    toks = WRD.findall(unicodedata.normalize("NFC", re.sub(r"<!--.*?-->", " ", text)).lower())
    cyr = [t for t in toks if CYR.search(t)]; kz = [t for t in cyr if KKONLY & set(t)]
    return len(kz), len(cyr)


def kazakh_bearing(text, min_words=3, min_share=0.02):
    k, c = kazakh_counts(text); return k >= min_words and c > 0 and k / c >= min_share


# ---- per page scores ----
def score(reader, name):
    ref_raw = "\n".join(ref_lines[name]); hyp_md = text_of(reader, name)
    ref, hyp = norm(ref_raw), norm(hyp_md)
    lines, ru, kl = ref_split(name)
    row = {"cer_pct": round(100 * lev(hyp, ref) / len(ref), 1) if ref else None}
    rw, hw = words_score(ref), words_score(hyp)
    hit, tot = recall(rw, hw); row["recall"] = (hit, tot)
    fold = lambda ws: Counter(w.translate(HOMO) for w in ws)
    row["lookalike"] = sum((fold(rw) & fold(hw)).values()) - hit
    if ru and name not in ("multi-p1", "multi-p2"):
        row["ru_recall"] = recall(words_score(norm("\n".join(ru))), hw)
    if kl and name in ("kk", "kk-small", "dense", "ru-kk-mix"):
        kw = [w for w in words_score(norm("\n".join(kl))) if KKL & set(w)]
        row["kk_words"] = recall(kw, hw)
        rl = Counter(c for c in norm("\n".join(kl)).lower() if c in KKL); hl = Counter(c for c in hyp.lower() if c in KKL)
        rl2 = Counter({c: n for c, n in rl.items() if c in KKONLY}); hl2 = Counter({c: n for c, n in hl.items() if c in KKONLY})
        row["kk_letters"] = (sum((rl & hl).values()), sum(rl.values())); row["kk_letters_no_i"] = (sum((rl2 & hl2).values()), sum(rl2.values()))
    if name in TABLES:
        got = table_cells(hyp_md); rr = TABLES[name]
        row["cells"] = (sum(1 for r, x in zip(got, rr) for c, y in zip(r, x) if c.replace("№", "No") == y), sum(len(x) for x in rr))
    row["seconds"] = None
    return row


readers = ["ocr-current", "granite-fine", "granite-auto"]
S = {r: {n: score(r, n) for n in SET if (r == "ocr-current" or n in G[r.split("-")[1]]["pages"])} for r in readers}

# ---- guard ----
def guard(route, name, th):
    page = G[route]["pages"][name]
    gw = [w for w, _ in page["words"]]; gp = [p for _, p in page["words"]]
    ref = set(n_plain(w) for w in WRD.findall(norm("\n".join(ref_lines[name]))))
    ow = WRD.findall(norm(ocr[name]["markdown"]))
    dis = disagreements(gw, ow)
    wrong = {i for i, w in enumerate(gw) if n_plain(w) not in ref}
    lowp = {i for i, p in enumerate(gp) if p < th}
    unc = lowp | set(dis)
    return {"words": len(gw), "wrong": wrong, "lowp": lowp, "dis": set(dis), "unc": unc, "gw": gw, "gp": gp}


def guard_totals(route, th, names):
    t = Counter()
    for n in names:
        g = guard(route, n, th)
        t["words"] += g["words"]; t["wrong"] += len(g["wrong"])
        t["caught_p"] += len(g["wrong"] & g["lowp"]); t["caught_x"] += len(g["wrong"] & g["dis"]); t["caught"] += len(g["wrong"] & g["unc"])
        t["noise_p"] += len(g["lowp"] - g["wrong"]); t["noise_x"] += len(g["dis"] - g["wrong"]); t["noise"] += len(g["unc"] - g["wrong"])
    return dict(t)


ROUTED = [n for n in SET if not kazakh_bearing(ocr[n]["markdown"])]  # pages the Kazakh rule would send to Granite
constants = {}
choice = {}
for th in (0.6, 0.7, 0.8):
    t = guard_totals("fine", th, SET); choice[th] = round(100 * t["noise_p"] / t["words"], 2)
ok = [th for th in (0.6, 0.7, 0.8) if choice[th] <= 3.0]
constants["GRANITE_THRESHOLD"] = max(ok) if ok else None
constants["threshold_noise_pct_by_probability_alone"] = choice
choice_routed = {}
for th in (0.6, 0.7, 0.8):
    t = guard_totals("fine", th, ROUTED); choice_routed[th] = round(100 * t["noise_p"] / t["words"], 2)
constants["threshold_noise_pct_routed_pages_only"] = choice_routed
TH = constants["GRANITE_THRESHOLD"] or 0.7

# ---- route rule ----
def set_recall(route, names=SET):
    h = t = 0
    for n in names:
        a, b = S[f"granite-{route}"][n]["recall"]; h += a; t += b
    return h, t
def set_subs(route, names=SET):
    c = 0; items = []
    for n in names:
        g = G[route]["pages"][n]
        if g["outcome"] != "read": continue
        gw = [w for w, _ in g["words"]]
        rw = WRD.findall(norm("\n".join(ref_lines[n])))
        for i, hw_, rw_, d in substitutions(gw, rw): items.append((n, hw_, rw_, d, g["words"][i][1]))
    return items
rec = {r: set_recall(r) for r in ("fine", "auto")}
rec_ru = {}
for r in ("fine", "auto"):
    h = t = 0
    for n in SET:
        x = S[f"granite-{r}"][n].get("ru_recall")
        if x: h += x[0]; t += x[1]
    rec_ru[r] = (h, t)
subs = {r: set_subs(r) for r in ("fine", "auto")}
auto_better_all = 100 * (rec["auto"][0] / rec["auto"][1] - rec["fine"][0] / rec["fine"][1])
auto_better_ru = 100 * (rec_ru["auto"][0] / rec_ru["auto"][1] - rec_ru["fine"][0] / rec_ru["fine"][1])
route_auto_wins = auto_better_all >= 0.5 and len(subs["auto"]) <= len(subs["fine"])
route_auto_wins_ru = auto_better_ru >= 0.5 and len(subs["auto"]) <= len(subs["fine"])
constants["GRANITE_ROUTE"] = "auto" if route_auto_wins else "fine"
ROUTE = constants["GRANITE_ROUTE"]
route_info = {"recall_all_fine": rec["fine"], "recall_all_auto": rec["auto"], "auto_minus_fine_all_points": round(auto_better_all, 2),
              "recall_ru_fine": rec_ru["fine"], "recall_ru_auto": rec_ru["auto"], "auto_minus_fine_ru_points": round(auto_better_ru, 2),
              "substitutions_fine": len(subs["fine"]), "substitutions_auto": len(subs["auto"]),
              "rule_by_all_text_says_auto": route_auto_wins, "rule_by_russian_text_says_auto": route_auto_wins_ru,
              "auto_chose_fine_route_on": {n: G["auto"]["pages"][n]["fine"] for n in GRANITE_PAGES}}
R = f"granite-{ROUTE}"

# ---- bars ----
bars = {}
RU_PAGES = [n for n in SET if "ru_recall" in S["ocr-current"][n]]
def agg(reader, key, names):
    h = t = 0
    for n in names:
        x = S[reader][n].get(key)
        if x: h += x[0]; t += x[1]
    return h, t
pct = lambda x: round(100 * x[0] / x[1], 2) if x[1] else None
ru_g, ru_o = agg(R, "ru_recall", RU_PAGES), agg("ocr-current", "ru_recall", RU_PAGES)
pg = {n: pct(S[R][n]["ru_recall"]) for n in RU_PAGES}; po = {n: pct(S["ocr-current"][n]["ru_recall"]) for n in RU_PAGES}
bars["B1"] = {"pass": pct(ru_g) >= 97 and pct(ru_g) >= pct(ru_o) - 1 and min(pg.values()) >= 90,
              "granite_ru_recall": [*ru_g, pct(ru_g)], "ocr_ru_recall": [*ru_o, pct(ru_o)], "min_page": min(pg, key=pg.get),
              "min_page_pct": min(pg.values()), "per_page_granite": pg, "per_page_ocr": po}
cg, co = agg(R, "cells", list(TABLES)), agg("ocr-current", "cells", list(TABLES))
bars["B2"] = {"pass": pct(cg) >= 95 and pct(cg) >= pct(co), "granite_cells": [*cg, pct(cg)], "ocr_cells": [*co, pct(co)],
              "per_page": {n: {"granite": S[R][n]["cells"], "ocr": S["ocr-current"][n]["cells"]} for n in TABLES}}
lg = sum(S[R][n]["lookalike"] for n in SET); lo = sum(S["ocr-current"][n]["lookalike"] for n in SET)
bars["B3"] = {"pass": lg <= lo and lg <= 2, "granite": lg, "ocr": lo,
              "granite_pages": {n: S[R][n]["lookalike"] for n in SET if S[R][n]["lookalike"]}, "ocr_pages": {n: S["ocr-current"][n]["lookalike"] for n in SET if S["ocr-current"][n]["lookalike"]}}
g_sub = []
for n, hw_, rw_, d, p in subs[ROUTE]:
    g = guard(ROUTE, n, TH); idx = [i for i, w in enumerate(g["gw"]) if w == hw_ and abs(g["gp"][i] - p) < 1e-9]
    g_sub.append({"page": n, "granite_word": hw_, "reference_word": rw_, "distance": d, "min_token_probability": p,
                  "in_uncertain_list": any(i in g["unc"] for i in idx), "flagged_by_probability": any(i in g["lowp"] for i in idx), "flagged_by_ocr": any(i in g["dis"] for i in idx)})
o_sub = []
for n in SET:
    ow = WRD.findall(norm(ocr[n]["markdown"])); rw = WRD.findall(norm("\n".join(ref_lines[n])))
    for i, a, b, d in substitutions(ow, rw): o_sub.append({"page": n, "ocr_word": a, "reference_word": b, "distance": d})
bars["B4"] = {"pass": len(g_sub) <= 2 and all(x["in_uncertain_list"] for x in g_sub), "routed_pages_only": [x for x in g_sub if x["page"] in ROUTED], "granite_substitutions": g_sub, "ocr_substitutions": o_sub,
              "fine_count": len(subs["fine"]), "auto_count": len(subs["auto"])}
KKSETS = ["kk", "kk-small", "dense", "ru-kk-mix"]
kwg, kwo = agg(R, "kk_words", KKSETS), agg("ocr-current", "kk_words", KKSETS)
klg, klo = agg(R, "kk_letters", KKSETS), agg("ocr-current", "kk_letters", KKSETS)
kl2g, kl2o = agg(R, "kk_letters_no_i", KKSETS), agg("ocr-current", "kk_letters_no_i", KKSETS)
bars["B5"] = {"pass": pct(kwg) >= 95 and pct(kwg) >= pct(kwo) - 2 and pct(klg) >= 95,
              "granite_kk_words": [*kwg, pct(kwg)], "ocr_kk_words": [*kwo, pct(kwo)], "granite_kk_letters": [*klg, pct(klg)], "ocr_kk_letters": [*klo, pct(klo)],
              "granite_kk_letters_without_i": [*kl2g, pct(kl2g)], "ocr_kk_letters_without_i": [*kl2o, pct(kl2o)],
              "per_page": {n: {"granite_words": S[R][n]["kk_words"], "ocr_words": S["ocr-current"][n]["kk_words"],
                               "granite_letters": S[R][n]["kk_letters"], "ocr_letters": S["ocr-current"][n]["kk_letters"],
                               "fine_words": S["granite-fine"][n]["kk_words"], "auto_words": S["granite-auto"][n]["kk_words"]} for n in KKSETS}}
tg, trg = guard_totals(ROUTE, TH, SET), guard_totals(ROUTE, TH, ROUTED)
def gsum(t): return {**t, "catch_pct": round(100 * t["caught"] / t["wrong"], 1) if t["wrong"] else None, "noise_pct": round(100 * t["noise"] / t["words"], 2)}
guard_pages = {}
for n in SET:
    g = guard(ROUTE, n, TH)
    guard_pages[n] = {"words": g["words"], "wrong": [(g["gw"][i], round(g["gp"][i], 3), i in g["lowp"], i in g["dis"]) for i in sorted(g["wrong"])],
                      "uncertain": len(g["unc"]), "lowp": len(g["lowp"]), "dis": len(g["dis"])}
bars["B6"] = {"pass": gsum(tg)["catch_pct"] >= 50 and gsum(tg)["noise_pct"] <= 5, "whole_set": gsum(tg), "routed_pages_only": gsum(trg), "routed_pages": ROUTED,
              "threshold_used": TH, "fine_whole_set_at_threshold": gsum(guard_totals("fine", TH, SET)), "auto_whole_set_at_threshold": gsum(guard_totals("auto", TH, SET)),
              "pass_routed_only": gsum(trg)["catch_pct"] >= 50 and gsum(trg)["noise_pct"] <= 5, "per_page": guard_pages}
pho = {n: (pct(S[R][n]["recall"]), pct(S["ocr-current"][n]["recall"])) for n in ("photo", "photo-pdf")}
bars["B7"] = {"pass": all(g >= 90 and g >= o for g, o in pho.values()), "granite_vs_ocr_recall_pct": pho}
def b8(route):
    out = {}
    for n in ("blank", "no-text"):
        g = G[route]["pages"][n]; w = len(WRD.findall(g["route_markdown"]))
        out[n] = {"outcome": g["outcome"], "tokens": g["tokens"], "words_added": w, "markdown_words": len(WRD.findall(re.sub(r"<!--.*?-->", " ", g["markdown"]))),
                  "ok": g["outcome"] in ("empty", "invalid") and w == 0}
    return out
bars["B8"] = {"pass": all(v["ok"] for r in ("fine", "auto") for v in b8(r).values()), "fine": b8("fine"), "auto": b8("auto"),
              "extra_multi_p6_noisy_blank_scan": {r: {"outcome": G[r]["pages"]["multi-p6"]["outcome"], "words": [w for w, _ in G[r]["pages"]["multi-p6"]["words"]],
                                                      "tokens": G[r]["pages"]["multi-p6"]["tokens"]} for r in ("fine", "auto")}}

# ---- time and memory (B9) ----
def peak_footprint(path):
    t = Path(path).read_text(); m = re.search(r"(\d+)\s+peak memory footprint", t); r = re.search(r"(\d+)\s+maximum resident set size", t)
    w = re.search(r"([\d.]+)\s+real", t)
    return {"footprint_bytes": int(m.group(1)) if m else None, "max_rss_bytes": int(r.group(1)) if r else None, "wall_s": float(w.group(1)) if w else None}
timing = {}
for route in ("fine", "auto"):
    for n in ROUNDS:
        d = load(f"granite-{route}", n); secs = {k: v["seconds"] for k, v in d["pages"].items()}
        txt = [v for k, v in secs.items() if k not in NOTEXT]
        fp = peak_footprint(LOGS / f"granite-{route}-{n}.time")
        timing[f"{route}-{n}"] = {"load_s": d["load_seconds"], "median_s_all": round(statistics.median(secs.values()), 2), "max_s_all": max(secs.values()),
                                  "max_page": max(secs, key=secs.get), "median_s_text_pages": round(statistics.median(txt), 2), "min_s_text": min(txt),
                                  "max_tokens": max(v["tokens"] for v in d["pages"].values()), "max_tokens_page": max(d["pages"], key=lambda k: d["pages"][k]["tokens"]),
                                  "mlx_peak_mib": d["mlx_peak_mib"], "peak_footprint_gb": round(fp["footprint_bytes"] / 1e9, 2), "max_rss_gb": round(fp["max_rss_bytes"] / 1e9, 2),
                                  "wall_s": fp["wall_s"], "mlx_peak_by_page_mib": {k: v["mlx_peak_mib"] for k, v in d["pages"].items()}, "pixels": {k: v["pixels"] for k, v in d["pages"].items()}, "total_page_seconds": round(sum(secs.values()), 1), "pages": len(secs), "per_page": secs}
for n in ROUNDS:
    d = load("ocr-current", n); fp = peak_footprint(LOGS / f"ocr-current-{n}.time")
    secs = [v["seconds"] for v in d["pages"].values()]
    timing[f"ocr-current-{n}"] = {"init_s": d["init_seconds"], "median_s": round(statistics.median(secs), 2), "max_s": max(secs), "min_s": min(secs),
                                  "peak_footprint_gb": round(fp["footprint_bytes"] / 1e9, 2), "wall_s": fp["wall_s"]}
b9 = {}
for n in ROUNDS:
    t = timing[f"{ROUTE}-{n}"]
    b9[n] = {"median_ok": t["median_s_all"] <= 4, "max_ok": t["max_s_all"] <= 10, "load_ok": t["load_s"] <= 3, "footprint_ok": t["peak_footprint_gb"] <= 4.5,
             "tokens_ok": t["max_tokens"] <= 2048}
bars["B9"] = {"pass": all(all(v.values()) for v in b9.values()), "by_run": b9, "route": ROUTE}

# ---- B10 ----
b10_rows = {}
for n in sorted(ocr):
    k, c = kazakh_counts(ocr[n]["markdown"])
    b10_rows[n] = {"kazakh_words": k, "cyrillic_words": c, "share_pct": round(100 * k / c, 2) if c else 0.0, "classed_kazakh": kazakh_bearing(ocr[n]["markdown"]),
                   "expected": n in EXPECTED_KK}
b10_pages = [n for n in b10_rows if n not in ("blank",) or True]
false_kk = [n for n, r in b10_rows.items() if r["classed_kazakh"] and not r["expected"]]
missed = [n for n, r in b10_rows.items() if not r["classed_kazakh"] and r["expected"]]
bars["B10"] = {"pass": not false_kk and not missed, "false_kazakh": false_kk, "missed": missed, "rows": b10_rows}
grid = []
for mw in (1, 2, 3, 4, 5, 6, 8):
    for ms in (0.0, 0.005, 0.01, 0.015, 0.02, 0.025, 0.03, 0.04, 0.05, 0.07, 0.10):
        fk = [n for n in b10_rows if kazakh_bearing(ocr[n]["markdown"], mw, ms) and n not in EXPECTED_KK]
        ms_ = [n for n in b10_rows if not kazakh_bearing(ocr[n]["markdown"], mw, ms) and n in EXPECTED_KK]
        grid.append({"min_words": mw, "min_share": ms, "false_kazakh": fk, "missed": ms_})
bars["B10"]["grid"] = [g for g in grid if not g["missed"]][:0] or grid
constants["KK_MIN_WORDS"], constants["KK_MIN_SHARE"] = 3, 0.02
if not bars["B10"]["pass"]:
    both = [g for g in grid if not g["false_kazakh"] and not g["missed"]]
    nomiss = [g for g in grid if not g["missed"]]
    pick = both[0] if both else (min(nomiss, key=lambda g: len(g["false_kazakh"])) if nomiss else None)
    constants["KK_pair_if_B10_fails"] = pick

res = {"constants": constants, "route": route_info, "bars": bars, "timing": timing,
       "scores": {r: {n: {k: v for k, v in row.items()} for n, row in S[r].items()} for r in readers},
       "outcomes": {route: {n: {"outcome": G[route]["pages"][n]["outcome"], "tokens": G[route]["pages"][n]["tokens"], "fine": G[route]["pages"][n]["fine"]} for n in GRANITE_PAGES} for route in ("fine", "auto")},
       "substitution_lists": {r: subs[r] for r in ("fine", "auto")},
       "versions": {"granite": G["fine"]["versions"], "ocr": load("ocr-current", 2)["versions"]}}
OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=lambda o: sorted(o) if isinstance(o, set) else str(o)))
print("constants", json.dumps(constants, ensure_ascii=False))
for b, v in bars.items(): print(b, "PASS" if v["pass"] else "FAIL")
