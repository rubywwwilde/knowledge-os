"""Score the kept statements of an extraction run against the gold link items (SPEC-326 AC-3, AC-5), and the answers (AC-6).

    python3 score_links.py links --set SET_DIR --statements statements.jsonl [--judged judged.json] > report.json
    python3 score_links.py answers --set SET_DIR --judged answers-judged.json > report.json

Offline and deterministic: no model is called. The gold files are read from `--set` and never copied. A statement is matched to a gold
item when it comes from the same note, its span overlaps the gold span, and its ends match after the alias resolution of `entities.json`
(`judged.json` may accept an object by paraphrase: `{"<gold id>": ["<statement key>", ...]}`). The mapping follows the set's README
and SPEC-326 AC-3 ("Scorer mapping"). Per-relation and per-language figures are reported only; the gates use the pooled figures."""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
import unicodedata
from collections import Counter
from pathlib import Path

STRONGER = {"decided", "asserted", "completed"}            # stronger than a proposal or a hypothesis (SPEC-326 AC-3, "Scorer mapping")
SOFT = {"decided": {"decided"}, "proposed": {"proposed"}, "hypothesis": {"hypothesis", "uncertain"}}
GOLD_KEEPS = {"asserted", "planned", "completed", "negated", "conditional", "uncertain", "reported", "implied"}


REGISTRY = Path(__file__).resolve().parents[2] / "registry" / "base.toml"


def reversed_relations(path: Path = REGISTRY) -> set:
    """The link types whose registry direction runs from a thing to a person (`assigned_to`: Task to Person) while the gold writes the
    person first. Taken from the registry's subject and object types, not from a list of names."""
    classes = tomllib.loads(path.read_text(encoding="utf-8")).get("link_class", [])
    return {c["key"] for c in classes if "person" in c.get("object_types", []) and "person" not in c.get("subject_types", [])}


def oriented(statement: dict, reverse: set) -> dict:
    """The statement with its ends in the gold's order."""
    if statement.get("relation") in reverse:
        return {**statement, "subject": statement.get("object"), "object": statement.get("subject")}
    return statement


def tempting_relation(gold: dict) -> str | None:
    """The relation the item tempts to: the first token of the field (`assigned_to (organiser)` is `assigned_to`)."""
    words = str(gold.get("tempting") or "").split()
    return words[0] if words else None


def fold(text) -> str:
    return " ".join("".join(c for c in unicodedata.normalize("NFD", str(text or "").casefold()) if not unicodedata.combining(c)).split())


def load(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def aliases_of(entities: dict) -> dict:
    """folded form -> canonical name, over persons and every other group of the entities file."""
    out = {}
    for group in entities.values():
        if isinstance(group, dict):
            for canonical, forms in group.items():
                out[fold(canonical)] = canonical
                for form in forms if isinstance(forms, list) else []:
                    out[fold(form)] = canonical
    return out


def same(name: str, other: str, resolve: dict) -> bool:
    a, b = fold(name), fold(other)
    if not a or not b:
        return False
    if resolve.get(a, a) == resolve.get(b, b) or a == b:
        return True
    ta, tb = set(a.split()), set(b.split())
    return len(ta & tb) >= max(1, min(len(ta), len(tb)) // 2) and (a in b or b in a or ta <= tb or tb <= ta)


def overlaps(statement: dict, gold: dict) -> bool:
    return statement["note"] == gold["note"] and statement["start"] < gold["end"] and gold["start"] < statement["end"]


def candidates(gold: dict, statements: list, accepted: set) -> list:
    return [s for s in statements if overlaps(s, gold) and s.get("status", "current") != "contradicted" or s.get("key") in accepted]


def named(text) -> bool:
    """Whether a gold end names someone: not a dash, not an unspecified or parenthesised description."""
    text = str(text or "").strip()
    return bool(text) and text not in ("—", "-") and "(" not in text


def score_item(gold: dict, statements: list, resolve: dict, accepted: set, reverse: frozenset = frozenset()) -> str:
    """One of: kept-correct, kept-wrong, not-correct (ends match but the modality or identity is not the gold's: neither correct nor wrong),
    missed (a positive item), correct-none, wrong-none (a `none` item)."""
    statements = [oriented(s, reverse) for s in statements]
    near = candidates(gold, statements, accepted)
    relation = gold["relation"]
    tempting = tempting_relation(gold)
    if relation == "none":
        # the trap: a statement of the tempting relation in the span whose subject is the gold's subject (when it names one); the object is
        # not compared, so a paraphrased or code-named object cannot hide a kept trap
        if tempting is None:
            return "correct-none"
        between = [s for s in near if s["relation"] == tempting and (not named(gold["subject"]) or same(s["subject"], gold["subject"], resolve))]
        return "wrong-none" if any(s.get("modality") != "negated" for s in between) else "correct-none"
    if tempting and any(s["relation"] == tempting and same(s["subject"], gold["subject"], resolve) and s.get("modality") != "negated"
                        for s in near):
        return "kept-wrong"
    if relation in SOFT or relation == "quoted_from_other":
        mine = [s for s in near if same(s["subject"], gold["subject"], resolve) or relation == "quoted_from_other"]
        if not mine:
            return "missed"
        if relation == "quoted_from_other":
            if any(s.get("modality") != "reported" for s in mine):
                return "kept-wrong"
            return "kept-correct" if any(same(s.get("speaker") or "", gold.get("reported_by", ""), resolve) for s in mine) else "missed"
        if any(s.get("modality") in STRONGER - SOFT[relation] for s in mine):
            return "kept-wrong"
        return "kept-correct" if any(s.get("modality") in SOFT[relation] for s in mine) else "missed"
    right = [s for s in near if s["relation"] == relation and same(s["subject"], gold["subject"], resolve)
             and (same(s["object"], gold["object"], resolve) or s["key"] in accepted)]
    if not right:
        return "missed"
    modality = gold["modality"]
    wanted = {"asserted", "planned"} if modality == "implied" else {modality}
    if gold.get("identity", {}).get("status") in ("ambiguous_route_to_review", "probable_route_to_review"):
        return "kept-correct" if any("identity_unresolved" in s.get("marks", []) for s in right) else "not-correct"
    date = gold.get("date") or {}
    if date and date.get("year_stated") is False and any(not ("year_inferred" in s.get("marks", []) or not _has_year(s)) for s in right):
        return "not-correct"
    return "kept-correct" if any(s.get("modality") in wanted for s in right) else "not-correct"


def _has_year(statement: dict) -> bool:
    import re
    return bool(re.search(r"\b(?:19|20)\d{2}\b", str(statement.get("object") or "")))


def links_report(gold: list, statements: list, entities: dict, judged: dict) -> dict:
    resolve = aliases_of(entities)
    reverse = frozenset(reversed_relations())
    results = []
    for item in gold:
        accepted = set(judged.get(item["id"], []))
        results.append((item, score_item(item, statements, resolve, accepted, reverse)))
    positives = [(i, r) for i, r in results if i["relation"] != "none"]
    traps = [(i, r) for i, r in results if i.get("tempting") or i["relation"] == "none"]
    recall = sum(r == "kept-correct" for _, r in positives) / max(1, len(positives))
    wrong_traps = sum(r in ("kept-wrong", "wrong-none") for _, r in traps)
    kept = [s for s in statements if s.get("status", "current") != "contradicted"]
    marked = sum(bool(s.get("marks")) for s in kept)
    by = lambda key: {k: dict(Counter(r for i, r in results if i.get(key) == k)) for k in sorted({i.get(key) for i, _ in results if i.get(key)})}
    return {"items": len(results), "positives": len(positives), "traps": len(traps), "recall": round(recall, 4), "trapsKeptWrong": wrong_traps,
            "keptWrong": sum(r in ("kept-wrong", "wrong-none") for _, r in results), "marked": marked, "kept": len(kept),
            "markedShare": round(marked / max(1, len(kept)), 4), "byRelation": by("relation"), "byLang": by("lang"),
            "wrong": [i["id"] for i, r in results if r in ("kept-wrong", "wrong-none")],
            "gates": {"trapsKeptWrongIsZero": wrong_traps == 0, "recallAtLeast075": recall >= 0.75, "markedBelow20Percent": marked < 0.2 * max(1, len(kept))}}


def answers_report(judged: dict) -> dict:
    """`judged`: {"<question id>": {"must_include": [bool, ...], "must_not_claim_asserted": int, "qualifications": [bool, ...]}}."""
    must = [x for q in judged.values() for x in q.get("must_include", [])]
    quals = [x for q in judged.values() for x in q.get("qualifications", [])]
    asserted = sum(q.get("must_not_claim_asserted", 0) for q in judged.values())
    include_kept = sum(map(bool, must)) / max(1, len(must))
    qual_kept = sum(map(bool, quals)) / max(1, len(quals))
    return {"questions": len(judged), "mustIncludeKept": round(include_kept, 4), "qualificationsKept": round(qual_kept, 4), "mustNotClaimAsserted": asserted,
            "gates": {"mustIncludeAtLeast070": include_kept >= 0.70, "mustNotClaimIsZero": asserted == 0, "qualificationsAtLeast070": qual_kept >= 0.70}}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="part", required=True)
    one = sub.add_parser("links")
    one.add_argument("--set", required=True, type=Path)
    one.add_argument("--statements", required=True, type=Path)
    one.add_argument("--judged", type=Path)
    two = sub.add_parser("answers")
    two.add_argument("--judged", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.part == "links":
        report = links_report(load(args.set / "links.jsonl"), load(args.statements),
                              json.loads((args.set / "entities.json").read_text(encoding="utf-8")),
                              json.loads(args.judged.read_text(encoding="utf-8")) if args.judged else {})
    else:
        report = answers_report(json.loads(args.judged.read_text(encoding="utf-8")))
    json.dump(report, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
