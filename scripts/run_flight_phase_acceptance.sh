#!/usr/bin/env bash
set -euo pipefail

cycles=${1:-1}
output_dir=${S600_FLIGHT_PHASE_OUTPUT:-generated/flight-phase}
mkdir -p "$output_dir"

python3 -m unittest discover -s tests/python -p 'test_flight_phase.py' -v
python3 scripts/x5_mavlink.py simulate-flight \
  --cycles "$cycles" \
  --output "$output_dir/simulation.jsonl" \
  --analysis "$output_dir/analysis.json"
python3 scripts/validate_flight_phase.py \
  --input "$output_dir/analysis.json" \
  --cycles "$cycles" \
  --output "$output_dir/acceptance.json"
