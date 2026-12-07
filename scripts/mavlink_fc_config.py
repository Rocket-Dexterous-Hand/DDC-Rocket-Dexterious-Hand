#!/usr/bin/env python3
import argparse
import json
import time

from pymavlink import mavutil


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("port")
    parser.add_argument("--baud", type=int, default=921600)
    parser.add_argument("--timeout", type=float, default=12.0)
    args = parser.parse_args()
    connection = mavutil.mavlink_connection(
        args.port, baud=args.baud, source_system=255, source_component=190,
        dialect="ardupilotmega")
    heartbeat = connection.wait_heartbeat(timeout=5)
    if heartbeat is None:
        raise RuntimeError("no MAVLink heartbeat received")
    connection.mav.param_request_list_send(
        connection.target_system, connection.target_component)
    parameters = {}
    parameter_count = None
    started = time.monotonic()
    while time.monotonic() - started < args.timeout:
        message = connection.recv_match(type="PARAM_VALUE", blocking=True, timeout=0.2)
        if message is None:
            continue
        parameters[message.param_id] = message.param_value
        parameter_count = message.param_count
        if len(parameters) >= message.param_count:
            break
    relevant = {
        name: value for name, value in sorted(parameters.items())
        if name.startswith(("SERIAL5_", "BRD_SER5_", "SR5_", "MAV_", "SIGN", "SEC_"))
    }
    result = {
        "heartbeat": {
            "system": heartbeat.get_srcSystem(),
            "component": heartbeat.get_srcComponent(),
        },
        "parameters_received": len(parameters),
        "parameter_count": parameter_count,
        "relevant": relevant,
    }
    connection.close()
    print(json.dumps(result, indent=2))
    return 0 if parameters else 2


if __name__ == "__main__":
    raise SystemExit(main())
