#!/usr/bin/env python3
import argparse
import json
import os


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=int, default=6250000)
    parser.add_argument("--divisor", type=int, default=7)
    parser.add_argument("--current", type=int, default=893000)
    parser.add_argument("--minimum-kbps", type=int, default=800)
    parser.add_argument("--maximum-kbps", type=int, default=1000)
    parser.add_argument("--output", default="generated/baud-optimization.json")
    args = parser.parse_args()
    if args.base <= 0 or args.divisor <= 0 or args.minimum_kbps <= 0:
        raise ValueError("base, divisor, and minimum must be positive")
    if args.maximum_kbps < args.minimum_kbps:
        raise ValueError("maximum must be >= minimum")
    actual = args.base / args.divisor
    candidates = []
    for kbps in range(args.minimum_kbps, args.maximum_kbps + 1):
        candidate = kbps * 1000
        candidates.append({
            "candidate_baud": candidate,
            "actual_baud": actual,
            "error_percent": abs(candidate - actual) / candidate * 100,
        })
    candidates.sort(key=lambda item: (item["error_percent"], -item["candidate_baud"]))
    best = candidates[0]
    result = {
        "base_baud": args.base,
        "divisor": args.divisor,
        "actual_baud": actual,
        "current_baud": args.current,
        "current_error_percent": abs(args.current - actual) / args.current * 100,
        "best_candidate": best,
        "current_is_best": best["candidate_baud"] == args.current,
        "top_candidates": candidates[:8],
        "search": {
            "minimum_kbps": args.minimum_kbps,
            "maximum_kbps": args.maximum_kbps,
            "parameter_constraint": "integer kbps",
            "apply": False,
        },
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w") as output:
        json.dump(result, output, indent=2)
        output.write("\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
