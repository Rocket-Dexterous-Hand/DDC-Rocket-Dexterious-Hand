#!/usr/bin/env python3
"""Run the uncalibrated offline MuJoCo landing check.

This is simulated functional evidence only: hardware_qualified=false. It does
not access hardware, arm a vehicle, or emit real actuator commands.
"""

import argparse
import json
import os
import sys


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))

from x5_mavlink.landing_dynamics import run_landing_simulation, validation_errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output")
    args = parser.parse_args()
    result = run_landing_simulation()
    errors = validation_errors(result)
    report = result.report()
    report.update({
        "errors": errors,
        "offline_only": True,
        "flight_qualified": False,
        "bench_safety_qualified": False,
    })
    if args.output:
        os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
        with open(args.output, "w") as output:
            json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
            output.write("\n")
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
