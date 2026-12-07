#!/usr/bin/env bash
# Install the SAM3 Python package after fetching repos and preparing its PyTorch environment.
set -euo pipefail
source "$(dirname "$0")/config.sh"
"$SAM_PYTHON" -m pip install -e "$SAM3_DIR"
