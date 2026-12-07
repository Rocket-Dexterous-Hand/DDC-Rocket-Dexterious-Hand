# X5 MAVLink Bridge v0.1.0

Python X5/ArduPilot telemetry bridge: serial reconnect, MAVLink parsing, local UDP distribution, JSONL recording, shared-memory latest frames, systemd watchdog, offline flight-phase analysis, and simulation.

## Requirements

Python 3.10+ and `pyserial==3.5`. Install with `python3 -m pip install --target .deps/python -r requirements.txt` when using the supplied systemd unit.

## Test

```bash
PYTHONPATH=.deps/python python3 -m unittest discover -s tests/python -p 'test_*.py'
python3 scripts/x5_mavlink.py bench --count 10000 --rate-hz 1000 --output generated/fc-bench.json
```

## Deployment

Install under `/opt/x5-control-link`, create the `x5dev` service account with serial access, then run `sudo scripts/install_x5_fc_service.sh`. Review `config/x5-fc-bridge.service` before installation.

The configured bridge reads `/dev/ttyS1` at host baud 921600 and records `/opt/x5-control-link/generated/fc.jsonl`. UDP defaults to X5 loopback, not THOR. The working flight-controller setting during development was `SERIAL5_BAUD=893000`; do not change it automatically.

Only one process may open the flight-controller serial port. MAVROS is optional and is not bundled. No real-time hardware qualification, offline retransmission, or physical actuator output is claimed.
