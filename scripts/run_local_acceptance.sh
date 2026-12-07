#!/usr/bin/env bash
set -euo pipefail

build_dir=${1:-build}
build_type=${2:-Release}
count=${3:-10000}

cmake -S . -B "$build_dir" \
  -DCMAKE_BUILD_TYPE="$build_type" \
  -DS600_ENABLE_SANITIZERS="${S600_ENABLE_SANITIZERS:-OFF}"
cmake --build "$build_dir" -j"${S600_BUILD_JOBS:-2}"
ctest --test-dir "$build_dir" --output-on-failure
python3 scripts/x5_mavlink.py bench --count "$count" --rate-hz 1000 \
  --output "${S600_MAVLINK_BENCH_OUTPUT:-generated/fc-bench.json}"
./scripts/run_local_benchmark.sh "$build_dir" "$count" "${S600_PERIOD_US:-1000}" \
  "${S600_BENCH_OUTPUT:-generated/benchmark.json}"
