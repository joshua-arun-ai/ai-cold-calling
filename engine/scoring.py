"""Log, check and compare the scored test calls (issues #4 and #5).

Usage:
  python -m engine.scoring                       averages per stack and model
  python -m engine.scoring add --stack pipecat --llm claude --script restaurant_cafe \
      --tester alex --latency 4 --voice 3 --interruptions 4 --on-script 5 --notes "..."
  python -m engine.scoring decide                score and cost side by side, and a pick
                                                 once there are enough calls
"""
from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from statistics import mean

from engine.costs import cost_breakdown
from engine.script import SCRIPTS_DIR

FIELDS = ("latency", "voice", "interruptions", "on_script")
COLUMNS = ("date", "stack", "llm", "script", "tester", *FIELDS, "notes")
DEFAULT_PATH = "research/scores.csv"

# The three stacks we test, and which cost option each is priced as.
STACKS = {"pipecat": "pipecat_self", "livekit": "livekit_cloud", "vapi": "vapi"}

# A stack needs this many scored calls before we let it be picked, and the
# winner must lead by this much overall, otherwise cost decides.
MIN_CALLS_PER_STACK = 5
CLEAR_LEAD = 0.3


def validate_row(row: dict) -> dict:
    """Check one score row and return it cleaned. Raises ValueError with a plain message."""
    missing = [c for c in COLUMNS if c != "notes" and not str(row.get(c, "")).strip()]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")
    clean = {c: str(row.get(c, "") or "").strip() for c in COLUMNS}
    clean["stack"] = clean["stack"].lower()
    if clean["stack"] not in STACKS:
        raise ValueError(f"stack must be one of {sorted(STACKS)}, got {clean['stack']!r}")
    if not (SCRIPTS_DIR / f"{clean['script']}.yaml").exists():
        raise ValueError(f"no script called {clean['script']!r} in engine/scripts")
    try:
        date.fromisoformat(clean["date"])
    except ValueError:
        raise ValueError(f"date must look like 2027-01-02, got {clean['date']!r}") from None
    for f in FIELDS:
        try:
            score = int(clean[f])
        except ValueError:
            raise ValueError(f"{f} must be a whole number 1 to 5, got {clean[f]!r}") from None
        if not 1 <= score <= 5:
            raise ValueError(f"{f} must be 1 to 5, got {score}")
        clean[f] = str(score)
    return clean


def load_rows(path: str) -> list[dict]:
    """Read and check every row. A bad row stops with its line number."""
    p = Path(path)
    if not p.exists():
        return []
    rows = []
    with p.open(newline="") as f:
        for line, row in enumerate(csv.DictReader(f), start=2):
            try:
                rows.append(validate_row(row))
            except ValueError as e:
                raise ValueError(f"{path} line {line}: {e}") from None
    return rows


def add_row(path: str, row: dict) -> dict:
    """Check a new score and append it to the CSV, writing the header if the file is new."""
    clean = validate_row(row)
    p = Path(path)
    new_file = not p.exists() or p.stat().st_size == 0
    with p.open("a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        if new_file:
            writer.writeheader()
        writer.writerow(clean)
    return clean


def _averages(rows: list[dict]) -> dict:
    averages = {k: round(mean(int(r[k]) for r in rows), 2) for k in FIELDS}
    averages["overall"] = round(mean(averages.values()), 2)
    return averages


def summarise(path: str) -> list[dict]:
    """Averages per stack and LLM, best first."""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in load_rows(path):
        groups[(row["stack"], row["llm"])].append(row)
    summary = [
        {"stack": stack, "llm": llm, "calls": len(rows), **_averages(rows)}
        for (stack, llm), rows in sorted(groups.items())
    ]
    return sorted(summary, key=lambda s: s["overall"], reverse=True)


def decide(path: str, to: str = "mobile", min_calls: int = MIN_CALLS_PER_STACK,
           clear_lead: float = CLEAR_LEAD) -> dict:
    """Put each stack's score next to its cost a minute and say whether we can pick yet.

    Rules: every stack needs min_calls scored calls. If the best overall score
    leads the next by at least clear_lead, it wins. If not, the cheaper of the
    close ones wins, because the calls could not tell them apart.
    """
    by_stack: dict[str, list[dict]] = defaultdict(list)
    for row in load_rows(path):
        by_stack[row["stack"]].append(row)
    table = []
    for stack, cost_key in STACKS.items():
        rows = by_stack.get(stack, [])
        entry = {"stack": stack, "calls": len(rows),
                 "usd_per_min": cost_breakdown(cost_key, to=to)["total"]}
        entry.update(_averages(rows) if rows else {k: None for k in (*FIELDS, "overall")})
        table.append(entry)
    table.sort(key=lambda e: (e["overall"] is None, -(e["overall"] or 0), e["usd_per_min"]))

    short = [e["stack"] for e in table if e["calls"] < min_calls]
    if short:
        need = sum(max(0, min_calls - e["calls"]) for e in table)
        return {"table": table, "pick": None,
                "reason": f"Not enough calls yet: {', '.join(short)} need {min_calls} each "
                          f"({need} more calls in total)."}
    best = table[0]
    close = [e for e in table if best["overall"] - e["overall"] < clear_lead]
    if len(close) == 1:
        runner_up = table[1]
        reason = (f"{best['stack']} scores {best['overall']}, a clear lead over "
                  f"{runner_up['stack']} on {runner_up['overall']}.")
        return {"table": table, "pick": best["stack"], "reason": reason}
    cheapest = min(close, key=lambda e: e["usd_per_min"])
    names = ", ".join(e["stack"] for e in close)
    reason = (f"{names} are within {clear_lead} of each other on score, so the cheapest, "
              f"{cheapest['stack']} at ${cheapest['usd_per_min']} a minute, wins.")
    return {"table": table, "pick": cheapest["stack"], "reason": reason}


def _print_table(rows: list[dict], header: list[str]) -> None:
    print(" | ".join(header))
    for r in rows:
        print(" | ".join("-" if r[h] is None else str(r[h]) for h in header))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Test-call scores")
    ap.add_argument("--file", default=DEFAULT_PATH)
    sub = ap.add_subparsers(dest="cmd")
    add = sub.add_parser("add", help="log one scored call")
    for name in ("stack", "llm", "script", "tester"):
        add.add_argument(f"--{name}", required=True)
    for name in FIELDS:
        add.add_argument(f"--{name.replace('_', '-')}", dest=name, required=True)
    add.add_argument("--date", default=date.today().isoformat())
    add.add_argument("--notes", default="")
    dec = sub.add_parser("decide", help="score against cost, and a pick once there are enough calls")
    dec.add_argument("--to", choices=("mobile", "landline"), default="mobile")
    dec.add_argument("--min-calls", type=int, default=MIN_CALLS_PER_STACK)
    # Old usage: python -m engine.scoring research/scores.csv
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0].endswith(".csv"):
        argv = ["--file", argv[0], *argv[1:]]
    args = ap.parse_args(argv)

    try:
        if args.cmd == "add":
            row = add_row(args.file, {c: getattr(args, c, "") for c in COLUMNS})
            print(f"Logged {row['stack']} call by {row['tester']}: "
                  + ", ".join(f"{f} {row[f]}" for f in FIELDS))
        elif args.cmd == "decide":
            result = decide(args.file, to=args.to, min_calls=args.min_calls)
            _print_table(result["table"], ["stack", "calls", *FIELDS, "overall", "usd_per_min"])
            print()
            print(("Pick: " + result["pick"] + ". ") if result["pick"] else "", end="")
            print(result["reason"])
        else:
            results = summarise(args.file)
            if not results:
                print("No scored calls yet.")
            else:
                _print_table(results, ["stack", "llm", "calls", *FIELDS, "overall"])
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
