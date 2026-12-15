"""Markdown tables for the part 8 section of REPORT.md, from runs/scores-part8.json. argv: scores.json"""
import json, sys
d = json.load(open(sys.argv[1])); S = d["scores"]; b = d["bars"]
def cell(row):
    if row is None: return "—"
    h, t = row["recall"]; s = f"{row['cer_pct']} % · {h}/{t}"
    if "cells" in row: s += f" · cells {row['cells'][0]}/{row['cells'][1]}"
    if row["lookalike"]: s += f" · look-alike {row['lookalike']}"
    if "kk_words" in row: s += f" · kk words {row['kk_words'][0]}/{row['kk_words'][1]}"
    return s
print("| Page | ocr-current | granite-fine | granite-auto | fine outcome · tokens |\n|---|---|---|---|---|")
for n in S["ocr-current"]:
    g = S["granite-fine"].get(n); o = d["outcomes"]["fine"].get(n)
    print(f"| {n} | {cell(S['ocr-current'][n])} | {cell(g)} | {cell(S['granite-auto'].get(n))} | {(o['outcome'] + ' · ' + str(o['tokens'])) if o else 'not sent (not admitted)'} |")
print("\n| Page | ocr-current Russian-line recall | granite-fine |\n|---|---|---|")
for n, v in b["B1"]["per_page_granite"].items(): print(f"| {n} | {b['B1']['per_page_ocr'][n]} % | {v} % |")
print("\nGuard per page (granite-fine, threshold %s):\n\n| Page | words | wrong | wrong listed (prob / OCR / either) | right listed |\n|---|---|---|---|---|" % b["B6"]["threshold_used"])
for n, v in b["B6"]["per_page"].items():
    w = v["wrong"]; p = sum(1 for x in w if x[2]); x_ = sum(1 for x in w if x[3]); e = sum(1 for x in w if x[2] or x[3])
    print(f"| {n} | {v['words']} | {len(w)} | {p} / {x_} / {e} | {v['uncertain'] - e} |")
print("\nKazakh rule on ocr-current text:\n\n| Page | Kazakh words | Cyrillic words | share | classed Kazakh-bearing | expected |\n|---|---|---|---|---|---|")
for n, r in b["B10"]["rows"].items(): print(f"| {n} | {r['kazakh_words']} | {r['cyrillic_words']} | {r['share_pct']} % | {r['classed_kazakh']} | {r['expected']} |")
print("\nTiming and memory:\n\n| Run | load s | median s/page | max s (page) | max tokens (page) | MLX peak MiB | peak footprint GB | wall s |\n|---|---|---|---|---|---|---|---|")
for k, v in d["timing"].items():
    if k.startswith("ocr"): print(f"| {k} | init {v['init_s']} | {v['median_s']} | {v['max_s']} | — | — | {v['peak_footprint_gb']} | {v['wall_s']} |")
    else: print(f"| {k} | {v['load_s']} | {v['median_s_all']} | {v['max_s_all']} ({v['max_page']}) | {v['max_tokens']} ({v['max_tokens_page']}) | {v['mlx_peak_mib']} | {v['peak_footprint_gb']} | {v['wall_s']} |")
print("\nSubstitutions (granite-fine):")
for x in b["B4"]["granite_substitutions"]: print(f"- {x['page']}: `{x['granite_word']}` for `{x['reference_word']}` (distance {x['distance']}, probability {x['min_token_probability']}, listed: {x['in_uncertain_list']})")
print("\nSubstitutions (ocr-current):")
for x in b["B4"]["ocr_substitutions"]: print(f"- {x['page']}: `{x['ocr_word']}` for `{x['reference_word']}` (distance {x['distance']})")
