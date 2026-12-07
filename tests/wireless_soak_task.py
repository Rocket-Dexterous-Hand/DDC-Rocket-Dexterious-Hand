#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
import re
import statistics
import subprocess
import time


def percentile(samples, fraction):
    if not samples:
        return None
    ordered = sorted(samples)
    index = min(len(ordered) - 1, max(0, int(len(ordered) * fraction) - 1))
    return ordered[index]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="s600")
    parser.add_argument("--target", default="10.20.45.42")
    parser.add_argument("--remote-dir", default="/root/s600-control-link")
    parser.add_argument("--duration", type=int, default=30)
    parser.add_argument("--output", default="generated/wireless-soak-result.json")
    args = parser.parse_args()
    if args.duration < 5:
        raise SystemExit("duration must be at least 5 seconds")

    remote_report = f"{args.remote_dir}/generated/wireless-soak-bench.json"
    remote_raw = remote_report + ".bin"
    client = f"cd {args.remote_dir} && ./build/s600_client status"
    subprocess.run(["ssh", "-o", "BatchMode=yes", args.host, client],
                   check=True, capture_output=True, timeout=10)

    bench_command = [
        "ssh", "-o", "BatchMode=yes", args.host,
        f"cd {args.remote_dir} && ./build/s600_bench "
        f"--count {args.duration * 1000} --period-us 1000 --timeout-ms 100 "
        "--budget-us 200 --output generated/wireless-soak-bench.json",
    ]
    ping_command = ["ping", "-c", str(args.duration * 5), "-i", "0.2", "-W", "1", args.target]
    bench = subprocess.Popen(bench_command, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
    ping = subprocess.Popen(ping_command, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)

    ssh_samples = []
    ssh_failures = []
    started = time.monotonic()
    requests = args.duration * 4
    try:
        for index in range(requests):
            target_time = started + index * 0.25
            time.sleep(max(0, target_time - time.monotonic()))
            request_started = time.monotonic_ns()
            result = subprocess.run(
                ["ssh", "-o", "BatchMode=yes", args.host, client],
                capture_output=True, text=True, timeout=8,
            )
            elapsed_ms = (time.monotonic_ns() - request_started) / 1e6
            if result.returncode == 0:
                try:
                    payload = json.loads(result.stdout.strip().splitlines()[-1])
                    if payload["status"] == "ok":
                        ssh_samples.append(elapsed_ms)
                    else:
                        ssh_failures.append({"index": index, "error": payload})
                except (ValueError, KeyError, IndexError) as error:
                    ssh_failures.append({"index": index, "error": str(error)})
            else:
                ssh_failures.append({"index": index, "error": result.stderr.strip()})
        bench_stdout, bench_stderr = bench.communicate(timeout=args.duration + 30)
        ping_stdout, ping_stderr = ping.communicate(timeout=10)
    finally:
        if bench.poll() is None:
            bench.terminate()
            bench.wait(timeout=10)
        if ping.poll() is None:
            ping.terminate()
            ping.wait(timeout=10)

    if bench.returncode not in (0, 2):
        raise RuntimeError(f"remote benchmark failed: {bench_stdout}\n{bench_stderr}")
    control = json.loads(bench_stdout.strip().splitlines()[-1])
    ping_match = re.search(r"rtt min/avg/max/mdev = ([0-9.]+)/([0-9.]+)/([0-9.]+)/", ping_stdout)
    loss_match = re.search(r"(\d+) packets transmitted, (\d+) received, (\d+)% packet loss", ping_stdout)
    ping_result = {
        "loss_percent": int(loss_match.group(3)) if loss_match else None,
        "rtt_ms_min_avg_max": [float(value) for value in ping_match.groups()] if ping_match else None,
        "stderr": ping_stderr.strip(),
    }
    ssh_result = {
        "requests": requests,
        "successful": len(ssh_samples),
        "failed": len(ssh_failures),
        "latency_ms_p50": round(percentile(ssh_samples, 0.50) or 0, 3),
        "latency_ms_p95": round(percentile(ssh_samples, 0.95) or 0, 3),
        "latency_ms_avg": round(statistics.mean(ssh_samples), 3) if ssh_samples else 0,
        "latency_ms_max": round(max(ssh_samples), 3) if ssh_samples else 0,
        "failures": ssh_failures,
    }
    overall_pass = (
        control.get("passed") is True
        and control.get("lost") == 0
        and not ssh_failures
        and ping_result["loss_percent"] == 0
    )
    result = {
        "task": "WIRELESS-S600-SOAK-001",
        "duration_s": args.duration,
        "scope": "Wi-Fi SSH management plus S600 simulated loopback control; no physical actuator",
        "ssh": ssh_result,
        "ping": ping_result,
        "control": control,
        "overall_pass": overall_pass,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    local_control = output.parent / "wireless-soak-bench.json"
    local_raw = output.parent / "wireless-soak-bench.json.bin"
    subprocess.run(["scp", "-q", "-o", "BatchMode=yes",
                    f"{args.host}:{remote_report}", str(local_control)], check=True, timeout=15)
    subprocess.run(["scp", "-q", "-o", "BatchMode=yes",
                    f"{args.host}:{remote_raw}", str(local_raw)], check=True, timeout=30)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if overall_pass else 2


if __name__ == "__main__":
    raise SystemExit(main())
