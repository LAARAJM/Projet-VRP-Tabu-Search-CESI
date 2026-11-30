import argparse
import math
from pathlib import Path

from .benchmark import run


def main():
    solution_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Download data and compare CVRP solvers.")
    parser.add_argument("config", type=Path, nargs="?", default=solution_dir / "experiments/demo.json")
    parser.add_argument("--output", type=Path, default=solution_dir / "results")
    parser.add_argument("--color", choices=["auto", "always", "never"], default="auto")
    parser.add_argument("--acceptable-gap", type=float, default=7.0)
    args = parser.parse_args()
    if not math.isfinite(args.acceptable_gap) or args.acceptable_gap < 0:
        parser.error("--acceptable-gap must be finite and nonnegative")
    try:
        folder = run(args.config, args.output, color={"auto": None, "always": True, "never": False}[args.color],
                     target=args.acceptable_gap)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f"Cannot run experiments: {exc}\n")
    print(f"Results: {folder.resolve()}")


if __name__ == "__main__":
    main()
