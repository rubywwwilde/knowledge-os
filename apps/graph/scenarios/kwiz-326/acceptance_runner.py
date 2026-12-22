"""The operator's paid runner of SPEC-326's acceptance, with the guard of `acceptance_budget.py` on every call.

    python3 acceptance_runner.py plan --plan PLAN.json                 # print what would be asked; spends nothing
    python3 acceptance_runner.py run  --plan PLAN.json --stand-file F  # spend, only with --confirm-paid

`PLAN.json` is a list of steps: `{"id", "route", "argv": [...], "repeat": 1, "hedge": 1}`; `route` is one of the routes of
`acceptance_budget.ROUTES`. Each repeat is one guarded call (all its hedged copies are reserved at the route's maximum before any starts): `argv` runs as a child process with its own
environment (the operator puts the keys there; this file reads and prints none), the child's last stdout line of the form
`{"cost_usd": 0.0031}` is the real cost, and anything else books the route's maximum. The runner stops at the first `Ceiling`.
Hedged steps (`"hedge": n`) start n copies in threads, each guarded on its own. Paths are arguments; nothing here names a machine.
The runner never runs on the hidden part's files unless the plan names them: that is the operator's choice, not a default."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import acceptance_budget as budget_mod  # noqa: E402

TIMEOUT_SECONDS = 600


def cost_of(stdout: str):
    """The cost the child reported on its last JSON line, or None."""
    for line in reversed((stdout or "").strip().splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            return None
        return value.get("cost_usd") if isinstance(value, dict) else None
    return None


def one_call(budget, step: dict, execute, reservation) -> dict:
    """Run one reserved call and settle it. A failure after the call may have been sent settles at the maximum."""
    try:
        code, out = execute(step["argv"])
        booked = budget.settle(reservation, cost_of(out) if code == 0 else None)
        return {"id": step["id"], "code": code, "usd": booked}
    except BaseException:
        if not reservation.done:
            budget.settle(reservation, None)
        raise


def subprocess_execute(argv, timeout: float = TIMEOUT_SECONDS):
    """Run the child with a timeout; a child that does not finish is a failed call (booked at the maximum)."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, ""
    return done.returncode, done.stdout


def run_plan(plan: list, budget, execute=subprocess_execute) -> list:
    """Each step reserves all its hedged copies before any starts; the first refusal stops the plan."""
    results, lock = [], threading.Lock()

    def worker(step, reservation):
        try:
            result = one_call(budget, step, execute, reservation)
        except Exception as error:                      # a failed child: booked at the maximum already
            result = {"id": step["id"], "failed": type(error).__name__}
        with lock:
            results.append(result)

    for step in plan:
        copies = max(1, int(step.get("hedge", 1)))
        for _ in range(int(step.get("repeat", 1))):
            try:
                reservations = budget.reserve_many(step["route"], copies)
            except budget_mod.Ceiling as error:
                results.append({"id": step["id"], "refused": str(error)})
                return results
            threads = [threading.Thread(target=worker, args=(step, r)) for r in reservations]
            [t.start() for t in threads]
            [t.join() for t in threads]
    return results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("part", choices=("plan", "run"))
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--stand-file", type=Path, help="the shared stand's record; required for `run`")
    parser.add_argument("--confirm-paid", action="store_true")
    parser.add_argument("--timeout", type=float, default=TIMEOUT_SECONDS, help="seconds a child call may run")
    args = parser.parse_args(argv)
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    if args.part == "plan":
        per_route = {}
        for step in plan:
            per_route[step["route"]] = per_route.get(step["route"], 0) + int(step.get("repeat", 1)) * max(1, int(step.get("hedge", 1)))
        json.dump({"calls": per_route}, sys.stdout, indent=1)
        sys.stdout.write("\n")
        return 0
    if not args.confirm_paid:
        sys.stderr.write("refused: a paid run needs --confirm-paid\n")
        return 2
    if args.stand_file is None:
        sys.stderr.write("refused: `run` needs --stand-file, the shared stand's record\n")
        return 2
    try:
        results = run_plan(plan, budget_mod.Budget(stand_file=args.stand_file), lambda argv: subprocess_execute(argv, args.timeout))
    except budget_mod.Ceiling as error:
        sys.stderr.write(f"refused: {error}\n")
        return 2
    for result in results:
        sys.stdout.write(json.dumps(result) + "\n")
    return 1 if any("refused" in r for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
