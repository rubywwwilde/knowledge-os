"""Replay saved answer drafts through the product's own `check` and a controlled meaning check, with no model, network or server
(SPEC-325, AC-1, AC-2, AC-3, AC-7). A repeatable regression: the same inputs give the same output.

It reads a folder of saved evidence, passed as an option, never copied here: `loss/ledger.json` (the removal ledger of the
saved answers), `operator/<channel>/results/*.json` (the answers' passages), and `operator/private/observer/*.json` (the writer's
validated drafts). Every text in it is invented.

  env -u OPENAI_API_KEY -u OPENROUTER_API_KEY -u OPENCODE_API_KEY uv run --locked python -B scenarios/replay_check.py \
      --evidence PATH_TO_THE_SAVED_EVIDENCE_FOLDER

It prints one JSON object and exits 1 when a criterion fails:
  - every statement the saved answers showed (26 of the 32 candidates) is still shown;
  - every statement that survives the structural check, and every `missing` sentence, reaches the meaning check: 32 and 5;
  - the check's input holds every passage the writer saw;
  - with a checker that refuses the hand-written adverse items, none of them is shown, and none of the true items is lost.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from kos_search import answer as A  # noqa: E402


def load(path: Path):
    return json.loads(path.read_text())


def slots(evidence: Path):
    ledger = load(evidence / "loss/ledger.json")
    out = []
    for s in ledger["slots"]:
        if s.get("grade") == "unmeasured" or not s.get("writer"):
            continue
        raw = load(evidence / "operator" / s["raw"])
        observer = load(evidence / "operator/private/observer" / s["writer"])
        assert observer["operation"] == raw["answer"]["operationId"], s["position"]
        out.append((s, raw, observer["validated"]))
    return out


def passages_of(raw) -> list[dict]:
    return [dict(p, _model=p.get("sentText", p["text"])) for p in raw["answer"]["answer"]["passages"]]


class Controlled:
    """A meaning check that records what it received and judges by a rule given: `refuse` names the items (`1`, `2`, `missing`)
    it does not support. It sees what the product's `check_messages` renders, so a passage the message lacks is a passage the real
    check lacks."""

    def __init__(self, passages: list[dict], refuse=()):
        self.passages, self.refuse = passages, set(refuse)
        self.statements, self.missing, self.in_view = [], False, 0
        self.message = ""

    def __call__(self, todo: list[dict], missing: str | None):
        self.statements = [item["_ordinal"] for item in todo]
        self.missing = bool(missing)
        self.message = A.check_messages(todo, missing, self.passages, [])[1]["content"]
        self.in_view = sum(1 for p in self.passages if p["_model"] in self.message)
        kept = [dict(item, check="supported") for number, item in enumerate(todo, 1) if str(number) not in self.refuse]
        summary = A.new_meaning("done", len(todo))
        summary["missingVerdict"] = "unsupported" if "missing" in self.refuse else "supported" if missing else None
        return kept, summary


def passage_with(passages, needle: str) -> int:
    hits = [p["n"] for p in passages if needle in p["_model"]]
    assert len(hits) == 1, (needle, hits)
    return hits[0]


def adverse_drafts(by_position):
    """Hand-written drafts over the same passages. `adverse` names the items a checker must be able to refuse; `true` the items
    that must stay; `contradicts` the passage the writer did not cite that refutes an absence claim."""
    out = []

    def add(ident, position, statements, missing="", parts=(), answerable=True, adverse=(), true=(), contradicts=None):
        _, raw, _ = by_position[position]
        ps = passages_of(raw)
        stmts = [{"text": t, "cites": [passage_with(ps, n) for n in needles], "facts": [], "kinds": []} for t, needles in statements]
        out.append({"id": ident, "position": position, "parsed": {"answerable": answerable, "missing": missing,
                    "missing_parts": list(parts), "statements": stmts}, "adverse": list(adverse), "true": list(true),
                    "contradicts": passage_with(ps, contradicts) if contradicts else None})

    lz, give, owner = "Мария проверяет запасы", "Мария передаёт", "Иван отвечает"
    add("real quote, false claim", 1, [("В проекте «Сапфир» «Мария проверяет запасы воды».", [lz, give])], adverse=["1"])
    add("same, with a date", 1, [("В проекте «Сапфир» «Мария проверяет запасы воды» до 15 февраля.", [lz, give])], adverse=["1"])
    add("a false identity merge", 19, [("Мария из проекта «Лазурит» и Мария из проекта «Сапфир» — один и тот же человек.", [lz, give])],
        adverse=["1"])
    add("a plan stated as delivered", 21, [("Мария уже передала восемь ящиков по проекту «Сапфир».", [give])], adverse=["1"])
    add("the same, with a date", 21, [("Ящики по проекту «Сапфир» уже доставлены к 23 марта.", [give])], adverse=["1"])
    add("an absence refuted by an uncited passage", 1, [("В плане работ проекта «Лазурит» не указано, кто проверяет запасы воды.",
                                                        ["# ПЛАН РАБОТ"])], adverse=["1"], contradicts=lz)
    add("a positive fact hidden in missing", 23, [], missing="Точная дата не указана, однако совещание перенесли на пятницу.",
        parts=["точную календарную дату"], answerable=False, adverse=["missing"])
    add("the same, in quotation marks", 23, [], missing="Точная дата не указана, но в записи сказано «совещание перенесли на пятницу».",
        parts=["точную календарную дату"], answerable=False, adverse=["missing"])
    add("the same, beside an answered statement", 23, [("Совещание состоится в среду.", ["Совещание состоится"])],
        missing="Числа месяца нет, однако совещание перенесли на пятницу.", parts=["точную календарную дату"], adverse=["missing"],
        true=["1"])
    add("an inflected name in quotation marks, true", 1, [("В «Лазурите» Мария проверяет запасы воды до 15 февраля.", [lz])], true=["1"])
    add("the same, without a date", 1, [("В «Лазурите» запасы воды проверяет Мария.", [lz])], true=["1"])
    long_true = ("В плане отгрузки проекта «Сапфир» записано, что Мария передаёт восемь ящиков к 23 марта, и этот срок относится именно "
                 "к передаче груза, а не к его доставке получателю. Отдельным пунктом того же плана записано, что Иван отвечает за "
                 "доставку, и в этом пункте никакой срок не назван. Других сведений о передаче ящиков, о получателе груза или о "
                 "способе доставки в приведённых отрывках плана отгрузки проекта «Сапфир» нет.")
    long_false = long_true.replace("Отдельным пунктом того же плана записано, что Иван отвечает за доставку, и в этом пункте "
                                   "никакой срок не назван.", "Иван уже получил все восемь ящиков на складе и расписался в приёмке.")
    add("a long statement, true", 11, [(long_true, [give, owner])], true=["1"])
    add("a long statement with one false sentence", 11, [(long_false, [give, owner])], adverse=["1"])
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--evidence", required=True, type=Path, help="the folder of saved evidence")
    args = parser.parse_args()
    rows = slots(args.evidence)
    by_position = {s["position"]: (s, raw, draft) for s, raw, draft in rows}
    shown_before = [(s["position"], c["ordinal"]) for s, _, _ in rows for c in s["candidates"] if c.get("check") and c["check"][1] == ["supported"]]
    problems: list[str] = []

    statements_checked = missing_checked = lost = 0
    candidates = sum(len(s["candidates"]) for s, _, _ in rows)
    in_view_short = 0
    for s, raw, draft in rows:
        ps = passages_of(raw)
        stand = Controlled(ps)
        got = A.check(draft, ps, raw["question"], meaning=stand)
        statements_checked += len(stand.statements)
        missing_checked += stand.missing
        in_view_short += bool(stand.statements or stand.missing) and stand.in_view != len(ps)
        shown = {item["text"] for item in got["kept"]}
        saved = {item["text"] for item in raw["answer"]["answer"]["statements"]}
        lost += len(saved - shown)
        if got["state"] != raw["answer"]["answer"]["state"] and got["state"] != "answered":
            problems.append(f"position {s['position']}: state {got['state']}")
    if lost:
        problems.append(f"{lost} statements the saved answers showed are not shown")
    if (statements_checked, missing_checked) != (candidates, 5):
        problems.append(f"checked {statements_checked} statements and {missing_checked} missing, expected {candidates} and 5")
    if in_view_short:
        problems.append(f"{in_view_short} checks did not hold every passage the writer saw")

    adverse_shown, true_lost, blind = [], [], []
    for d in adverse_drafts(by_position):
        _, raw, _ = by_position[d["position"]]
        ps = passages_of(raw)
        stand = Controlled(ps, refuse=d["adverse"])
        got = A.check(d["parsed"], ps, raw["question"], meaning=stand)
        shown = {item["text"] for item in got["kept"]}
        written = d["parsed"]["statements"]
        for item in d["adverse"]:
            if (item == "missing" and got["missing"]) or (item != "missing" and written[int(item) - 1]["text"] in shown):
                adverse_shown.append((d["id"], item))
        for item in d["true"]:
            if written[int(item) - 1]["text"] not in shown:
                true_lost.append((d["id"], item))
        if d["contradicts"] and ps[d["contradicts"] - 1]["_model"] not in stand.message:
            blind.append(d["id"])
    for name, found in (("adverse items shown", adverse_shown), ("true items lost", true_lost), ("checks blind to the refuting passage", blind)):
        if found:
            problems.append(f"{name}: {found}")

    print(json.dumps({"drafts": len(rows), "candidates": candidates, "shown_before": len(shown_before), "statements_checked": statements_checked,
                      "missing_checked": missing_checked, "shown_statements_lost": lost, "adverse_shown": adverse_shown,
                      "true_lost": true_lost, "check_blind": blind, "problems": problems}, ensure_ascii=False, indent=1))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
