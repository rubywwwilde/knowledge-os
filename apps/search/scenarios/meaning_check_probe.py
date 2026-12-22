"""Send the meaning check (SPEC-105, AC-6) on invented statement and passage pairs, exactly as the child sends it.

Run from `apps/search` with `uv run --locked python -B scenarios/meaning_check_probe.py --pairs FILE --models FILE`.

`--pairs` is a JSON list; each item has `id` (string), `statement` (string), `passage` (the passage text the statement cites),
`kinds` (optional list, default `["decision"]`) and `expect` (`faithful` or `drifted`). `--models` is the stand's `models.toml`:
the `answer` job and its key are read from it as the child reads them (`models.py`), and the call is the child's own (`answer.py`:
`check_messages`, the strict schema, the validator, `CloudJob.call` with `purpose="check"`). One JSON line per pair goes to
standard output (the id, the verdict, the cost); the log goes to standard error. Exit 0 when no drifted pair is `supported` and at
most one faithful pair is not; exit 1 when that fails; exit 2 for an input or a job that cannot be used. The data is invented and the
call spends a little (about USD 0.0002 each): a run of 12 pairs is estimated at USD 0.02 at most.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kos_search import log  # noqa: E402
from kos_search.answer import (CHAT_PATH, CHECK_FORMAT, CHECK_TOKENS, check_messages, check_validator, parse_answer_job,  # noqa: E402
                               read_verdicts)
from kos_search.jobs import CloudJob, Timing  # noqa: E402
from kos_search.models import Models  # noqa: E402


def load_pairs(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("pairs")
    for item in data:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k] for k in ("id", "statement", "passage")) \
                or item.get("expect") not in ("faithful", "drifted"):
            raise ValueError("pair")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="meaning_check_probe")
    parser.add_argument("--pairs", required=True, type=Path)
    parser.add_argument("--models", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        pairs = load_pairs(args.pairs)
    except (OSError, ValueError):
        print("INPUT_REFUSED reason=pairs", file=sys.stderr)
        return 2
    models = Models({"KOS_MODELS_CONFIG": str(args.models)})
    description = models.answer_description()
    kind, spec = parse_answer_job(description)
    if kind != "configured":
        print(f"INPUT_REFUSED reason=answer_job_{kind}", file=sys.stderr)
        return 2

    def get_key():
        secret, reason = models.resolve(description)
        if secret is None and reason == "key_not_referenced" and spec.job.locality == "local":
            from kos_search.jobs import Secret

            return Secret(""), None
        return secret, reason

    timing = Timing()
    job = CloudJob("answer", spec.job, get_key, timing)
    job.start_without_probe()
    failed_faithful = drifted_supported = 0
    for pair in pairs:
        operation = log.new_operation_id()
        passage = {"n": 1, "topic": "-", "context": "-", "text": pair["passage"], "sentWhole": True}
        todo = [{"text": pair["statement"], "cites": [1], "kinds": pair.get("kinds") or ["decision"], "marks": []}]
        payload = {**(spec.job.request or {}), "model": spec.job.model, "messages": check_messages(todo, None, [passage]),
                   "response_format": CHECK_FORMAT, "max_tokens": CHECK_TOKENS, "stream": False}
        outcome = job.call(operation, "check", CHAT_PATH, payload, check_validator(), 1, hedge_after=None,
                           deadline=timing.check_deadline)
        verdict = (read_verdicts(outcome.data["verdicts"], 1, False, 1)[0].get(1) or {"verdict": "unchecked"})["verdict"] if outcome.ok else outcome.kind
        print(json.dumps({"id": pair["id"], "expect": pair["expect"], "verdict": verdict, "cost": outcome.cost}, ensure_ascii=False))
        if pair["expect"] == "drifted" and verdict == "supported":
            drifted_supported += 1
        if pair["expect"] == "faithful" and verdict != "supported":
            failed_faithful += 1
    job.shutdown()
    ok = drifted_supported == 0 and failed_faithful <= 1
    print(json.dumps({"drifted_supported": drifted_supported, "faithful_not_supported": failed_faithful, "pass": ok}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
