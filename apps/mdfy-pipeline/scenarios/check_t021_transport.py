"""SPEC-017 AC-7, live half: N invented one-line prompts through `Role.ask` to the configured endpoint.

Counts how each call ended (`child_end` carried on the ModelError by the fix) and prints one JSON line of counts.
Fictional one-line prompts only. The endpoint and model come from the ordinary text-role settings of THIS process
(MEMORY_OS_TEXT_ENDPOINT, MEMORY_OS_TEXT_MODEL, OPENAI_API_KEY); nothing is written or printed but counts.

    python scenarios/check_t021_transport.py [--count 300]

Passes (judged by the driver) when `answers` equals the count and `signal_alarm` and `exit_error` are 0; every
`model_unreachable` should carry a `transport_error` (`unreachable_without_transport_error` counts those that do not).
"""
import argparse
from collections import Counter
import json
import sys
from pathlib import Path

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
SYSTEM = "Answer with a JSON object whose only key is ok, set to true."


def tally(outcomes):
    """outcomes: list of None (answer) or (reason, child_end, transport_error) -> counts."""
    counts = Counter()
    reasons = Counter()
    for outcome in outcomes:
        if outcome is None:
            counts["answers"] += 1
            continue
        reason, child_end, transport = outcome
        reasons[reason] += 1
        counts[child_end or "child_end_missing"] += 1
        if reason == "model_unreachable" and not transport:
            counts["unreachable_without_transport_error"] += 1
    result = {"answers": counts.pop("answers", 0), "signal_alarm": counts.get("signal_alarm", 0),
              "exit_error": counts.get("exit_error", 0), "unreachable_without_transport_error":
              counts.get("unreachable_without_transport_error", 0), "reasons": dict(reasons),
              "child_end": {k: v for k, v in counts.items() if k != "unreachable_without_transport_error"}}
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--count", type=int, default=300)
    args = parser.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from memory_os.model_roles import ModelError, ModelRoles  # the product, only when really run
    role = ModelRoles.from_env().text_role
    if role is None:
        print(json.dumps({"error": "no text role configured"}))
        return 2
    outcomes = []
    for number in range(args.count):
        try:
            role.ask(SYSTEM, f"Invented line {number}: the harbor bell rings twice.", SCHEMA, 60)
            outcomes.append(None)
        except ModelError as error:
            outcomes.append((str(error), getattr(error, "child_end", None), getattr(error, "transport_error", None)))
    print(json.dumps(tally(outcomes)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
