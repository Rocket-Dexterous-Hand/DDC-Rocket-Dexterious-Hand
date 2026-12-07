# MAVLink Diagnostics v0.1.0

Read-oriented MAVLink tools for Matek H743/ArduPilot and RDK X5 development.

## Included

- Heartbeat probing, autopilot version and parameter queries.
- Short serial capture statistics and pymavlink configuration inspection.
- Filtered UDP relay and independent pymavlink relay/direct validation.
- UART baud-error calculation and hypothesis-driven debug logging.

## Requirements

Python 3.10+, `pyserial==3.5`, and `pymavlink==2.4.50`.

```bash
python3 -m pip install --target .deps/python -r requirements.txt
PYTHONPATH=.deps/python python3 -m unittest discover -s tests -p 'test_*.py'
```

Examples:

```bash
python3 scripts/mavlink_probe.py /dev/ttyS1 --baud 921600
python3 scripts/mavlink_query.py /dev/ttyS1 --baud 921600
```

Direct tools require exclusive serial access. Stop any bridge that owns the port before querying and restore it afterward. Do not run two writers on one flight-controller UART.

The UDP relay is for an isolated trusted network and permits only its read-oriented message whitelist. These tools do not arm, calibrate, flash, reboot, or intentionally drive motors or servos. Hardware connectivity must be verified separately; a local test pass is not evidence of a live aircraft link.
