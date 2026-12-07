#!/usr/bin/env python3
import argparse
import json
import time

from pymavlink import mavutil


def measure(name, connection, timeout):
    result = {"path": name}
    connection.mav.heartbeat_send(
        mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID,
        0, 0, 0, 3)
    heartbeat = connection.wait_heartbeat(timeout=5)
    result["heartbeat"] = heartbeat is not None
    started = time.monotonic_ns()
    connection.mav.command_long_send(
        connection.target_system, connection.target_component,
        mavutil.mavlink.MAV_CMD_REQUEST_AUTOPILOT_CAPABILITIES,
        0, 1, 0, 0, 0, 0, 0, 0)
    message = connection.recv_match(type="AUTOPILOT_VERSION", blocking=True, timeout=5)
    result["version_rtt_ms"] = (time.monotonic_ns() - started) / 1e6
    result["autopilot_version"] = message.to_dict() if message else None
    connection.mav.param_request_list_send(
        connection.target_system, connection.target_component)
    parameters = {}
    parameter_count = None
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        message = connection.recv_match(type="PARAM_VALUE", blocking=True, timeout=0.2)
        if message is None:
            continue
        parameters[message.param_id] = message.param_value
        parameter_count = message.param_count
        if len(parameters) >= parameter_count:
            break
    result["parameters_received"] = len(parameters)
    result["parameter_count"] = parameter_count
    result["relevant"] = {
        key: value for key, value in parameters.items()
        if key.startswith(("SERIAL5_", "BRD_SER5_", "SR5_", "MAV_", "SIGN", "SEC_"))
    }
    connection.close()
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--relay", required=True)
    parser.add_argument("--direct")
    parser.add_argument("--baud", type=int, default=921600)
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--output")
    args = parser.parse_args()
    results = {"relay": measure(
        "udp_relay",
        mavutil.mavlink_connection(
            "udpout:" + args.relay, source_system=255, source_component=190,
            dialect="ardupilotmega"), args.timeout)}
    if args.direct:
        results["direct"] = measure(
            "serial_direct",
            mavutil.mavlink_connection(
                args.direct, baud=args.baud, source_system=255,
                source_component=190, dialect="ardupilotmega"), args.timeout)
    results["residual_baud_error"] = {
        "fc_baud": 893000,
        "uart_actual_baud": 6250000 / 7,
        "error_percent": (893000 - 6250000 / 7) / 893000 * 100,
    }
    text = json.dumps(results, indent=2)
    print(text)
    if args.output:
        with open(args.output, "w") as output:
            output.write(text + "\n")


if __name__ == "__main__":
    main()
