#!/usr/bin/env bash
set -euo pipefail

systemctl is-active --quiet x5-fc-bridge
systemctl is-enabled --quiet x5-fc-bridge
python3 - <<'PY'
import json
import time

with open('/run/x5-fc-bridge/health.json') as source:
    health = json.load(source)
if health.get('state') != 'connected':
    raise SystemExit(f"bridge is not connected: {health}")
last_heartbeat = health.get('last_heartbeat_ns', 0)
if health.get('heartbeat_count', 0) <= 0 or health.get('published', 0) <= 0 or last_heartbeat <= 0:
    raise SystemExit(f"no valid heartbeat or published frame yet: {health}")
age_ms = (time.monotonic_ns() - last_heartbeat) / 1e6
if age_ms > 10000:
    raise SystemExit(f"heartbeat is stale by {age_ms:.1f} ms: {health}")
print(json.dumps({'service': 'active', 'heartbeat_age_ms': age_ms,
                  'published': health.get('published', 0)}))
PY
