#!/usr/bin/env bash
set -euo pipefail

build_dir=${1:-build}
count=${2:-10000}
period_us=${3:-1000}
output=${4:-generated/benchmark.json}
socket_path=generated/x5-benchmark.sock
mkdir -p generated "$(dirname "$output")"

udp_port=$(python3 -c 'import socket
s=socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')

"$build_dir/s600_server" \
  --local \
  --socket "$socket_path" \
  --udp-port "$udp_port" \
  --deadman-ms 500 >generated/benchmark-server.log 2>&1 &
server_pid=$!
cleanup() {
  kill "$server_pid" 2>/dev/null || true
  wait "$server_pid" 2>/dev/null || true
  rm -f "$socket_path"
}
trap cleanup EXIT

ready=0
for _ in $(seq 1 100); do
  if "$build_dir/s600_client" --local --socket "$socket_path" \
      --udp-port "$udp_port" status >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 0.02
done
if [[ "$ready" -ne 1 ]]; then
  printf 'Local simulated X5 server did not become ready\n' >&2
  exit 1
fi

budget_args=()
if [[ "${S600_BUDGET_US:-0}" -gt 0 ]]; then
  budget_args+=(--budget-us "$S600_BUDGET_US")
fi
if [[ "${S600_HARD_DEADLINE:-0}" == "1" ]]; then
  budget_args+=(--hard-deadline)
fi

"$build_dir/s600_bench" \
  --local \
  --socket "$socket_path" \
  --udp-port "$udp_port" \
  --count "$count" \
  --period-us "$period_us" \
  --timeout-ms 100 \
  --output "$output" \
  "${budget_args[@]}"
