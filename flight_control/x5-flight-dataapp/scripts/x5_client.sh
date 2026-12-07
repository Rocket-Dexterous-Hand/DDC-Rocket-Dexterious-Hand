#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 ]]; then
  printf 'usage: S600_REMOTE_DIR=/path/to/project %s [s600|USER@HOST] [client arguments]\n' "$0" >&2
  exit 64
fi

target=$1
shift
remote_dir=${S600_REMOTE_DIR:-${X5_REMOTE_DIR:-/root/s600-control-link}}
printf -v quoted_arguments ' %q' "$@"
printf -v quoted_directory '%q' "$remote_dir"
ssh_args=(-p "${X5_SSH_PORT:-22}")
if [[ -n "${X5_SSH_CONFIG:-}" ]]; then
  ssh_args+=(-F "$X5_SSH_CONFIG")
fi
ssh "${ssh_args[@]}" "$target" \
  "cd $quoted_directory && ./build/s600_client --local${quoted_arguments}"
