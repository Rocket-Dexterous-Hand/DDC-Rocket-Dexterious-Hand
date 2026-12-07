#!/usr/bin/env bash
set -euo pipefail

if ! command -v ros2 >/dev/null 2>&1; then
  printf 'ros2 is not installed\n' >&2
  exit 1
fi
if ! ros2 pkg list | grep -qx mavros; then
  printf 'mavros is not installed\n' >&2
  exit 1
fi

exec flock -n /tmp/x5-fc-serial.lock ros2 run mavros mavros_node --ros-args \
  -p fcu_url:=serial:///dev/ttyS1:921600 \
  -p target_system_id:=1 \
  -p target_component_id:=1
