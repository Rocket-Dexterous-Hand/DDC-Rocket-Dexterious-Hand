#!/usr/bin/env python3
import argparse
import json
import struct
import time

import serial

from mavlink_probe import x25_crc


CRC_EXTRA = {0: 50, 22: 220, 148: 178}


def make_frame(message_id, payload, sequence, crc_extra, system_id=255, component_id=190):
    header = bytes([len(payload), 0, 0, sequence, system_id, component_id])
    header += message_id.to_bytes(3, "little")
    checksum = x25_crc(header + payload + bytes([crc_extra]))
    return b"\xfd" + header + payload + checksum.to_bytes(2, "little")


def next_frame(buffer):
    for start, marker in enumerate(buffer):
        if marker not in (0xFD, 0xFE):
            continue
        if marker == 0xFE:
            if len(buffer) - start < 8:
                return None
            payload_length = buffer[start + 1]
            frame_end = start + 8 + payload_length
            if len(buffer) < frame_end:
                return None
            message_id = buffer[start + 5]
            payload_start = start + 6
            checksum_start = start + 6 + payload_length
            body = buffer[start + 1:payload_start + payload_length]
            system_id = buffer[start + 3]
            component_id = buffer[start + 4]
        else:
            if len(buffer) - start < 12:
                return None
            payload_length = buffer[start + 1]
            signature_length = 13 if buffer[start + 2] & 1 else 0
            frame_end = start + 12 + payload_length + signature_length
            if len(buffer) < frame_end:
                return None
            message_id = int.from_bytes(buffer[start + 7:start + 10], "little")
            payload_start = start + 10
            checksum_start = start + 10 + payload_length
            body = buffer[start + 1:payload_start + payload_length]
            system_id = buffer[start + 5]
            component_id = buffer[start + 6]
        if message_id not in CRC_EXTRA:
            del buffer[:start + 1]
            continue
        checksum = int.from_bytes(buffer[checksum_start:checksum_start + 2], "little")
        if checksum != x25_crc(body + bytes([CRC_EXTRA[message_id]])):
            del buffer[:start + 1]
            continue
        frame = {
            "message_id": message_id,
            "system_id": system_id,
            "component_id": component_id,
            "payload": buffer[payload_start:payload_start + payload_length],
        }
        del buffer[:frame_end]
        return frame
    if len(buffer) > 65536:
        del buffer[:-4096]
    return None


def receive_frames(connection, duration):
    buffer = bytearray()
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        buffer.extend(connection.read(4096))
        while True:
            frame = next_frame(buffer)
            if frame is None:
                break
            yield frame


def query_version(connection):
    payload = struct.pack("<7fHBBB", 1.0, 0, 0, 0, 0, 0, 0, 520, 1, 1, 0)
    connection.write(make_frame(76, payload, 0, 152))
    for frame in receive_frames(connection, 4):
        if frame["message_id"] != 148:
            continue
        data = frame["payload"]
        if len(data) < 60:
            continue
        return {
            "system_id": frame["system_id"],
            "component_id": frame["component_id"],
            "capabilities": int.from_bytes(data[0:8], "little"),
            "flight_sw_version_raw": int.from_bytes(data[8:12], "little"),
            "flight_sw_version_hex": "0x" + data[8:12][::-1].hex(),
            "middleware_sw_version": int.from_bytes(data[12:16], "little"),
            "os_sw_version": int.from_bytes(data[16:20], "little"),
            "board_version": int.from_bytes(data[20:24], "little"),
            "flight_custom_version": data[24:32].hex(),
            "vendor_id": int.from_bytes(data[48:50], "little"),
            "product_id": int.from_bytes(data[50:52], "little"),
            "uid": "0x" + data[52:60][::-1].hex(),
        }
    return None


def query_serial_parameters(connection, timeout):
    connection.write(make_frame(21, bytes([1, 1]), 1, 159))
    parameters = {}
    expected_count = None
    started = time.monotonic()
    for frame in receive_frames(connection, timeout):
        if frame["message_id"] != 22:
            continue
        data = frame["payload"]
        if len(data) < 25:
            continue
        name = data[8:24].split(b"\x00", 1)[0].decode("ascii", errors="replace")
        parameters[name] = {
            "value": struct.unpack_from("<f", data, 0)[0],
            "type": data[24],
            "index": int.from_bytes(data[6:8], "little"),
        }
        expected_count = int.from_bytes(data[4:6], "little")
        if expected_count and len(parameters) >= expected_count:
            break
    serial_parameters = {
        name: details["value"]
        for name, details in sorted(parameters.items())
        if name.startswith("SERIAL") or name == "SYSID_THISMAV"
    }
    return {
        "parameters_received": len(parameters),
        "parameter_count": expected_count,
        "elapsed_s": round(time.monotonic() - started, 3),
        "serial_parameters": serial_parameters,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("port")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--parameter-timeout", type=float, default=12.0)
    parser.add_argument("--skip-parameters", action="store_true")
    args = parser.parse_args()
    result = {"port": args.port}
    with serial.Serial(args.port, args.baud, timeout=0.05) as connection:
        result["autopilot_version"] = query_version(connection)
        if not args.skip_parameters:
            result["parameter_query"] = query_serial_parameters(connection, args.parameter_timeout)
    print(json.dumps(result, indent=2))
    return 0 if result["autopilot_version"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
