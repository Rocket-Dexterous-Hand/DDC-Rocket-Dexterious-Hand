#!/bin/sh
set -eu
printf '%s\n' "${S600_SSH_PASSWORD:?S600_SSH_PASSWORD is required}"
