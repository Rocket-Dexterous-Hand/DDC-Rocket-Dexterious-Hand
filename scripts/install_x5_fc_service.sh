#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  printf 'Run as root\n' >&2
  exit 1
fi

project_dir=${1:-/opt/x5-control-link}
if [[ ! -e /tmp/x5-fc-serial.lock ]]; then
  install -m 600 -o x5dev -g x5dev /dev/null /tmp/x5-fc-serial.lock
else
  chown x5dev:x5dev /tmp/x5-fc-serial.lock
  chmod 600 /tmp/x5-fc-serial.lock
fi
install -m 644 "$project_dir/config/x5-fc-bridge.service" /etc/systemd/system/x5-fc-bridge.service
systemctl daemon-reload
systemctl enable --now x5-fc-bridge
"$project_dir/scripts/check_x5_fc_service.sh"
