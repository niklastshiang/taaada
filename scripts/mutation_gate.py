#!/usr/bin/env python3
"""Fails when the tests catch fewer mutants than the minimum in CONSTRAINTS.md.

Reads the numbers `mutmut export-cicd-stats` writes after `mutmut run`. A mutant counts as
caught when a test fails on it or the tests run into the time limit. Exit 0: at or above the
minimum; 1: below it; 2: the numbers could not be read or the run is not complete.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import NoReturn

STATS = Path("mutants/mutmut-cicd-stats.json")


def bail(message: str) -> NoReturn:
    print(f"mutation-gate: {message}", file=sys.stderr)
    sys.exit(2)


def score(stats: object) -> float:
    """The share of mutants the tests catch, in percent."""
    if not isinstance(stats, dict):
        bail("the numbers are not a JSON object")
    counts = {}
    for name in ("killed", "timeout", "total", "check_was_interrupted_by_user"):
        value = stats.get(name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            bail(f"{name} is not a count")
        counts[name] = value
    if counts["check_was_interrupted_by_user"]:
        bail("the mutation run was interrupted")
    if counts["total"] == 0:
        bail("the mutation run made no mutants")
    return 100 * (counts["killed"] + counts["timeout"]) / counts["total"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--min", type=float, required=True, help="the minimum in percent")
    parser.add_argument("--stats", type=Path, default=STATS, help="what mutmut exported")
    args = parser.parse_args()
    try:
        stats = json.loads(args.stats.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        bail(f"could not read {args.stats}: {type(error).__name__}")
    caught = score(stats)
    if caught < args.min:
        print(
            f"mutation-gate: the tests catch {caught:.1f} % of the mutants, "
            f"the minimum is {args.min:g} %. `uv run --locked mutmut results` lists the rest.",
            file=sys.stderr,
        )
        sys.exit(1)
    print(f"mutation-gate: the tests catch {caught:.1f} % of the mutants")


if __name__ == "__main__":
    main()
