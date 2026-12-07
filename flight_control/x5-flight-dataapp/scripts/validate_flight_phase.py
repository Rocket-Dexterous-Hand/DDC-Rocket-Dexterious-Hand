#!/usr/bin/env python3
import argparse
import json
import math
import os


PHASE_TRUTH = {
    "CLIMB": 4.0,
    "HOVER": 8.0,
    "DESCENT": 13.0,
    "LANDING": 17.0,
    "LANDED": 21.0,
    "DISARMED": 24.0,
}


def percentile95(values):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * 0.95) - 1)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--cycles", type=int, required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    with open(args.input) as source:
        analysis = json.load(source)
    failures = []
    if not analysis.get("simulated"):
        failures.append("input is not marked simulated")
    for key in ("malformed", "unverified", "source_rejected"):
        if analysis["stats"].get(key):
            failures.append(f"{key}={analysis['stats'][key]}")
    errors = {phase: [] for phase in PHASE_TRUTH}
    candidate_errors = []
    disarm_errors = []
    for cycle in range(args.cycles):
        offset = cycle * 26.0
        segments = [segment for segment in analysis["segments"]
                    if offset <= segment["start_s"] < offset + 26]
        for phase, truth in PHASE_TRUTH.items():
            matches = [segment for segment in segments if segment["phase"] == phase]
            if phase == "DISARMED":
                matches = [segment for segment in matches if segment["start_s"] >= offset + 23]
            if len(matches) != 1:
                failures.append(f"cycle {cycle}: {phase} count={len(matches)}")
                continue
            error = matches[0]["detected_s"] - (offset + truth)
            errors[phase].append(abs(error))
            if abs(error) > 1.1:
                failures.append(f"cycle {cycle}: {phase} boundary error={error:.3f}s")
        events = [event for event in analysis["events"]
                  if offset <= event["time_s"] < offset + 26]
        touchdown = [event for event in events if event["type"] == "TOUCHDOWN_CANDIDATE"]
        on_ground = [event for event in events if event["type"] == "FC_ON_GROUND"]
        disarm = [event for event in events if event["type"] == "DISARM_READY"]
        if len(touchdown) != 1:
            failures.append(f"cycle {cycle}: touchdown candidate count={len(touchdown)}")
        else:
            error = touchdown[0]["time_s"] - (offset + 19.0)
            candidate_errors.append(abs(error))
            if not 0 <= error <= 1.0:
                failures.append(f"cycle {cycle}: touchdown error={error:.3f}s")
        if len(on_ground) != 1:
            failures.append(f"cycle {cycle}: FC_ON_GROUND count={len(on_ground)}")
        if len(disarm) != 1:
            failures.append(f"cycle {cycle}: DISARM_READY count={len(disarm)}")
        elif touchdown and on_ground:
            if not touchdown[0]["time_s"] < on_ground[0]["time_s"] < disarm[0]["time_s"]:
                failures.append(f"cycle {cycle}: unsafe event ordering")
            error = disarm[0]["time_s"] - (offset + 22.4)
            disarm_errors.append(abs(error))
            if abs(error) > 0.2:
                failures.append(f"cycle {cycle}: disarm timing error={error:.3f}s")
    metrics = {
        phase: {"p95_abs_error_s": percentile95(values),
                "max_abs_error_s": max(values) if values else None,
                "samples": len(values)}
        for phase, values in errors.items()
    }
    metrics["TOUCHDOWN_CANDIDATE"] = {
        "p95_abs_error_s": percentile95(candidate_errors),
        "max_abs_error_s": max(candidate_errors) if candidate_errors else None,
        "samples": len(candidate_errors),
    }
    metrics["DISARM_READY"] = {
        "p95_abs_error_s": percentile95(disarm_errors),
        "max_abs_error_s": max(disarm_errors) if disarm_errors else None,
        "samples": len(disarm_errors),
    }
    for phase, values in errors.items():
        if values and percentile95(values) > 0.8:
            failures.append(f"{phase}: P95 exceeds 0.8s")
    if candidate_errors and percentile95(candidate_errors) > 0.8:
        failures.append("TOUCHDOWN_CANDIDATE: P95 exceeds 0.8s")
    report = {
        "schema_version": 1,
        "offline_only": True,
        "offline_qualified": not failures,
        "simulated": True,
        "hardware_qualified": False,
        "flight_qualified": False,
        "bench_safety_qualified": False,
        "cycles": args.cycles,
        "records": analysis["stats"]["records"],
        "metrics": metrics,
        "failures": failures,
        "source_analysis": args.input,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w") as output:
        json.dump(report, output, indent=2)
        output.write("\n")
    print(json.dumps(report, indent=2))
    return 0 if not failures else 2


if __name__ == "__main__":
    raise SystemExit(main())
