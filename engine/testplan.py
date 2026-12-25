"""Plan the 20 scored test calls so every stack gets a fair share (issue #4).

Spreads the calls evenly across stacks, scripts and testers, and orders them
so no stack runs twice in a row (people get better at testing as they go, so
a stack tested only at the end would look better than it is).

Usage: python -m engine.testplan [--calls 20] [--testers alex,sam] [--out research/test-plan.csv]
Scripts still marked TODO are left out until they are written.
"""
from __future__ import annotations

import argparse
import csv
from itertools import cycle

import yaml

from engine.script import SCRIPTS_DIR
from engine.scoring import STACKS

DEFAULT_TESTERS = ("tester1", "tester2")


def ready_scripts() -> list[str]:
    """Scripts that are written (goal is not TODO), in name order."""
    names = []
    for path in sorted(SCRIPTS_DIR.glob("*.yaml")):
        data = yaml.safe_load(path.read_text()) or {}
        if str(data.get("goal", "")).strip() not in ("", "TODO"):
            names.append(path.stem)
    return names


def build_plan(calls: int = 20, stacks: list[str] | None = None, scripts: list[str] | None = None,
               testers: list[str] | None = None) -> list[dict]:
    """Return one row per call: number, stack, script, tester."""
    stacks = list(stacks or STACKS)
    scripts = list(scripts if scripts is not None else ready_scripts())
    testers = list(testers or DEFAULT_TESTERS)
    if calls < 1:
        raise ValueError("calls must be at least 1")
    if not stacks or not scripts or not testers:
        raise ValueError("need at least one stack, one written script and one tester")

    # Stacks rotate every call. Scripts and testers rotate once per full round
    # of stacks, so each stack meets every script and tester as evenly as the
    # numbers allow.
    script_cycle = cycle(scripts)
    tester_cycle = cycle(testers)
    plan = []
    script = tester = None
    for n in range(calls):
        if n % len(stacks) == 0:
            script, tester = next(script_cycle), next(tester_cycle)
            # Shift the stack order each round so no stack is always first.
            offset = (n // len(stacks)) % len(stacks)
            round_stacks = stacks[offset:] + stacks[:offset]
        plan.append({"call": n + 1, "stack": round_stacks[n % len(stacks)],
                     "script": script, "tester": tester})
    return plan


def write_plan(plan: list[dict], path: str) -> None:
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["call", "stack", "script", "tester"])
        writer.writeheader()
        writer.writerows(plan)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--calls", type=int, default=20)
    ap.add_argument("--testers", default=",".join(DEFAULT_TESTERS))
    ap.add_argument("--scripts", default="", help="comma list, default every written script")
    ap.add_argument("--out", default="", help="write the plan to this CSV as well")
    args = ap.parse_args(argv)
    plan = build_plan(
        calls=args.calls,
        scripts=[s for s in args.scripts.split(",") if s] or None,
        testers=[t for t in args.testers.split(",") if t],
    )
    print("call | stack | script | tester")
    for row in plan:
        print(f"{row['call']} | {row['stack']} | {row['script']} | {row['tester']}")
    if args.out:
        write_plan(plan, args.out)
        print(f"\nSaved to {args.out}")


if __name__ == "__main__":
    main()
